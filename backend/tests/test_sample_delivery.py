# -*- coding: utf-8 -*-
"""送检交割领域测试：封包、出箱件号、跨室签收、退运、箱单再打印与幂等。

覆盖业务陈述：
- 整批样品封包交割，库管确认出箱后才打印交割件号；
- 待交接/未出箱样品没有可签收件号；
- 每箱出箱时指定目的实验室，同号件跨室冲突时拒绝跨室签收；
- 分析申请的收样请求关联实际件号，重复录入查得到原签收，库管能核对未收到件数；
- 封包中撤出与出箱后退运都能在箱单上查出是否交运、能否签收、退运办理方；
- 已归档箱单保留原件号与实物内容，再打印追溯同一份原凭据；
- 重复提交件号只生效一次。
"""
from __future__ import annotations

import pytest

from app.services.analysis_request import AnalysisRequestService
from app.services.sample_delivery import (
    ITEM_DISPATCHED,
    ITEM_PENDING,
    ITEM_RECEIVED,
    ITEM_RETURNED,
    ITEM_WITHDRAWN,
    DeliveryError,
    SampleDeliveryService,
)
from app.store import store


@pytest.fixture(autouse=True)
def reset_store():
    store.reset()


@pytest.fixture()
def svc():
    return SampleDeliveryService()


def _registry(sample_no: str):
    return store.find_one_by("sample_registry", "样品编号", sample_no)


def _item(svc: SampleDeliveryService, package_id: int, sample_no: str):
    return next(
        it for it in svc._package_items(package_id) if it["样品编号"] == sample_no
    )


def _seed_two_lab_packages(svc: SampleDeliveryService):
    """甲室、乙室各封一箱；甲室再留一件待交样品（不封入任何箱）。"""
    lab_a = svc.create_package({
        "目的实验室": "甲室", "库管员": "王库管",
        "样品编号列表": ["SAMP-A-01", "SAMP-A-W3"],
    })
    lab_b = svc.create_package({
        "目的实验室": "乙室", "库管员": "王库管",
        "样品编号列表": ["SAMP-B-01", "SAMP-B-W3"],
    })
    # SAMP-A-02 保持“已入库、待交接”，不封包
    assert _registry("SAMP-A-02")["status"] == "已入库"
    return lab_a, lab_b


# ============================================================
# 1. 封包不产生件号，出箱确认才打印件号；待交接样品取不到件号
# ============================================================
def test_piece_no_only_assigned_after_dispatch(svc):
    package, _ = _seed_two_lab_packages(svc)

    # 封包中：无件号、不可签收
    for item in svc._package_items(package["id"]):
        assert item["交割件号"] is None
        assert item["状态"] == ITEM_PENDING
        assert item["可签收"] is False

    # 待交接样品在件号追踪里查不到
    with pytest.raises(DeliveryError, match="不会取得可签收件号"):
        svc.track_piece("W1")

    svc.confirm_dispatch(package["id"])
    pieces = sorted(it["交割件号"] for it in svc._package_items(package["id"]))
    assert pieces == ["W1", "W2"]
    assert all(it["状态"] == ITEM_DISPATCHED and it["可签收"] for it in
               svc._package_items(package["id"]))
    # 出箱后样品登记簿同步为已移交
    assert _registry("SAMP-A-01")["status"] == "已移交"


def test_only_checked_in_samples_can_be_sealed(svc):
    # 未登记/非已入库样品不能封包
    with pytest.raises(DeliveryError, match="只有已入库样品"):
        svc.create_package({
            "目的实验室": "甲室", "库管员": "王库管",
            "样品编号列表": ["SAMP-0001"],  # 种子中为待登记
        })
    with pytest.raises(DeliveryError, match="未在样品登记簿"):
        svc.create_package({
            "目的实验室": "甲室", "库管员": "王库管",
            "样品编号列表": ["NOT-EXIST-9"],
        })


# ============================================================
# 2. 甲乙室各有 W3：件号按实验室隔离，跨室签收被拒绝
# ============================================================
def test_same_piece_no_cross_lab_conflict_rejected(svc):
    package_a, package_b = _seed_two_lab_packages(svc)
    svc.confirm_dispatch(package_a["id"])
    svc.confirm_dispatch(package_b["id"])

    # 题面：甲室、乙室各有一件 W3。每件实物在自己箱内按序编号，
    # 这里构造两室各持一件同号 W3（分属不同封包、不同实物）。
    def make_w3(package, sample_no, sample_type):
        item_id = max(int(i["id"]) for i in store.rows("sample_delivery_item")) + 1
        svc._items().append({
            "id": item_id,
            "package_id": package["id"], "封包编号": package["封包编号"],
            "目的实验室": package["目的实验室"], "样品编号": sample_no,
            "样品类型": sample_type, "状态": ITEM_DISPATCHED,
            "交割件号": "W3", "可签收": True,
            "退运方": None, "退运原因": None, "变动时间": "2026-09-10",
            "事件": [{"时间": "2026-09-10", "动作": "出箱确认", "说明": "打印交割件号W3"}],
        })

    make_w3(package_a, "SAMP-A-W3", "海水样品")
    make_w3(package_b, "SAMP-B-W3", "生物样品")

    tracked = svc.track_piece("W3")
    assert tracked["命中条数"] == 2
    assert {d["目的实验室"] for d in tracked["明细"]} == {"甲室", "乙室"}

    # 乙室接收人拿 W3 却走甲室箱单口径（携带甲室封包编号）签收 -> 拒绝跨室
    with pytest.raises(DeliveryError, match="拒绝跨室签收"):
        svc.receive_piece(
            "W3", lab="乙室", receiver="乙室实验员",
            package_no=package_a["封包编号"])

    # 甲室凭自己箱单的 W3 正常签收，解析到甲室实物而不是乙室同号件
    ok = svc.receive_piece("W3", lab="甲室", receiver="甲室实验员")
    assert ok["重复提交"] is False
    assert ok["签收记录"]["样品编号"] == "SAMP-A-W3"

    # 乙室再签收自己的 W3，两份签收互不串号
    ok_b = svc.receive_piece("W3", lab="乙室", receiver="乙室实验员")
    assert ok_b["签收记录"]["样品编号"] == "SAMP-B-W3"
    assert len(store.rows("sample_delivery_receipt")) == 2


# ============================================================
# 3. 分析申请收样：关联实际件号、原签收可查、库管核对未收到件数
# ============================================================
def test_analysis_request_receive_links_piece_and_progress(svc):
    package_a, _ = _seed_two_lab_packages(svc)
    svc.confirm_dispatch(package_a["id"])
    req_svc = AnalysisRequestService()

    # 分析申请单（种子 id=1）录入甲室 W1
    result = req_svc.receive_sample(1, "W1", "甲室", "甲室实验员")
    assert result["重复提交"] is False
    req = store.find("analysis_request", 1)
    assert req["交割件号"] == "W1" and req["签收状态"] == "已签收"

    # 实验员再次录入同一件号：查得到原签收
    lookup = req_svc.lookup_piece("W1", "甲室")
    assert lookup["当前状态"] == ITEM_RECEIVED
    assert lookup["原签收记录"][0]["接收人"] == "甲室实验员"

    # 重复提交只生效一次
    again = req_svc.receive_sample(1, "W1", "甲室", "甲室实验员")
    assert again["重复提交"] is True
    assert len(store.rows("sample_delivery_receipt")) == 1

    # 库管核对：箱内两件，已签收1件，未收到 W2
    progress = svc.package_progress(package_a["id"])
    assert progress["已出箱件数"] == 2
    assert progress["已签收件数"] == 1
    assert progress["待签收件数"] == 1
    assert progress["未收到件号"] == ["W2"]


def test_receive_unknown_or_undispatched_piece_rejected(svc):
    package_a, _ = _seed_two_lab_packages(svc)
    # 未出箱：没有可签收件号
    with pytest.raises(DeliveryError, match="没有件号"):
        svc.receive_piece("W1", lab="甲室", receiver="甲室实验员")
    svc.confirm_dispatch(package_a["id"])
    # 不存在的件号
    with pytest.raises(DeliveryError, match="不存在或不是可签收件号"):
        svc.receive_piece("W99", lab="甲室", receiver="甲室实验员")


# ============================================================
# 4. 迟到的退运决定：封包中撤出 + 出箱后退运，箱单可查交运/签收/退运方
# ============================================================
def test_withdraw_before_dispatch_never_gets_piece_no(svc):
    package_a, _ = _seed_two_lab_packages(svc)
    # 封包进行中，迟到退运决定要求撤出一件
    item = svc.withdraw_item(package_a["id"], "SAMP-A-W3",
                             return_party="航次调查组", reason="站位复测需留船")
    assert item["状态"] == ITEM_WITHDRAWN
    assert item["交割件号"] is None and item["可签收"] is False

    svc.confirm_dispatch(package_a["id"])
    # 撤出件仍无件号，剩下一件取得 W1
    remaining = _item(svc, package_a["id"], "SAMP-A-01")
    withdrawn = _item(svc, package_a["id"], "SAMP-A-W3")
    assert remaining["交割件号"] == "W1"
    assert withdrawn["交割件号"] is None

    manifest = svc.get_manifest(package_a["id"])
    lines = {line["样品编号"]: line for line in manifest["实物明细"]}
    assert lines["SAMP-A-W3"]["能否签收"] == "不可签收"
    assert lines["SAMP-A-W3"]["是否已交运"] == "否"
    assert lines["SAMP-A-W3"]["退运办理方"] == "航次调查组"


def test_return_after_dispatch_voids_piece_but_keeps_manifest(svc):
    package_a, _ = _seed_two_lab_packages(svc)
    svc.confirm_dispatch(package_a["id"])
    w3 = _item(svc, package_a["id"], "SAMP-A-W3")
    assert w3["交割件号"] == "W2"

    # 出箱后迟到的退运决定
    ret = svc.register_return(package_a["id"], "SAMP-A-W3",
                              return_party="委托方实验室", reason="项目终止")
    assert ret["状态"] == ITEM_RETURNED and ret["可签收"] is False
    assert ret["交割件号"] == "W2"  # 原件号保留

    # 实验室从打印的箱单仍能查出：已交运、不可签收、退运由哪方办理
    manifest = svc.print_manifest(package_a["id"])
    line = next(x for x in manifest["实物明细"] if x["样品编号"] == "SAMP-A-W3")
    assert line["是否已交运"] == "是"
    assert line["能否签收"] == "不可签收"
    assert line["退运办理方"] == "委托方实验室"
    assert line["交割件号"] == "W2"

    # 用失效件号尝试签收 -> 拒绝并告知退运办理方
    with pytest.raises(DeliveryError, match="已登记退运"):
        svc.receive_piece("W2", lab="甲室", receiver="甲室实验员")


# ============================================================
# 5. 归档箱单保留原件号与实物内容，再打印追溯同一份原凭据
# ============================================================
def test_archived_manifest_keeps_original_pieces_and_reprints(svc):
    package_a, _ = _seed_two_lab_packages(svc)
    svc.confirm_dispatch(package_a["id"])
    svc.receive_piece("W1", lab="甲室", receiver="甲室实验员")
    svc.archive_package(package_a["id"])

    first = svc.print_manifest(package_a["id"])
    second = svc.print_manifest(package_a["id"])
    # 同一份原凭据：封包编号、件号、实物内容不变
    assert first["封包编号"] == second["封包编号"]
    assert [line["交割件号"] for line in first["实物明细"]] == \
           [line["交割件号"] for line in second["实物明细"]]
    assert [line["实物内容"] for line in first["实物明细"]] == \
           [line["实物内容"] for line in second["实物明细"]]
    # 再打印只是同一份原凭据的重复输出，打印次数留痕递增
    assert second["累计打印次数"] == first["累计打印次数"] + 1
    assert second["箱单状态"] == "已归档"


# ============================================================
# 6. 完整题面剧本：交错登记一件退运 -> 重新打印 -> 录原件号尝试签收 -> 核对
# ============================================================
def test_full_scenario_misregistered_return_then_reprint_and_verify(svc):
    # 甲室箱：SAMP-A-01、SAMP-A-W3；乙室箱：SAMP-B-01、SAMP-B-W3；
    # 甲室另有一件待交样品 SAMP-A-02
    package_a, package_b = _seed_two_lab_packages(svc)
    svc.confirm_dispatch(package_a["id"])
    svc.confirm_dispatch(package_b["id"])

    # 库管给甲室箱单办理出箱时“交错登记一件退运”：把 W2(SAMP-A-W3) 误办退运
    wrong = svc.register_return(
        package_a["id"], "SAMP-A-W3",
        return_party="库管临时代办", reason="出箱时交错登记的退运")
    original_piece_no = wrong["交割件号"]
    assert original_piece_no == "W2"

    # 重新打印箱单：原件号与实物内容仍在
    manifest = svc.print_manifest(package_a["id"])
    line = next(x for x in manifest["实物明细"] if x["样品编号"] == "SAMP-A-W3")
    assert line["交割件号"] == "W2"
    assert line["实物内容"] == "海水样品"
    assert line["退运办理方"] == "库管临时代办"

    # 在分析申请中录入原件号尝试签收 -> 被拒绝，提示退运去向
    req_svc = AnalysisRequestService()
    with pytest.raises(DeliveryError, match="退运由库管临时代办办理"):
        req_svc.receive_sample(2, original_piece_no, "甲室", "甲室实验员")

    # 可签收件数核对：甲室箱两件，W2退运不可签，仅 W1 可签
    progress = svc.package_progress(package_a["id"])
    assert progress["已出箱件数"] == 2
    assert progress["待签收件数"] == 1
    assert progress["已退运件数"] == 1
    assert progress["未收到件号"] == ["W1"]

    # 待交样品 SAMP-A-02 从未出箱，仍无任何可签收件号
    with pytest.raises(DeliveryError, match="不会取得可签收件号"):
        svc.track_piece("W3")
    assert _registry("SAMP-A-02")["status"] == "已入库"

    # 乙室 W2 与甲室同号口径独立，乙室签收不受甲室退运影响
    ok_b = svc.receive_piece("W2", lab="乙室", receiver="乙室实验员")
    assert ok_b["签收记录"]["样品编号"] == "SAMP-B-W3"
    # 库房与实验室只多出两份签收（甲室尚未签收成功）
    assert len(store.rows("sample_delivery_receipt")) == 1

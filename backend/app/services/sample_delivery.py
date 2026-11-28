"""送检交割领域服务。

样品登记簿缺少随箱交割凭据，本服务按“整批样品封包”建立送检交割文件：

- 库管员把已入库样品整批封包成一箱，封包阶段为“待交接”，不产生件号；
- 库管员确认出箱时才为每件实物打印交割件号（W1、W2……），并指定目的实验室；
- 接收人凭件号登记签收，件号按实验室隔离，跨室同号件一律拒绝跨室签收；
- 封包中可撤出（迟到的退运决定），出箱后可登记退运；
  撤出/退运件不会取得（或继续保有可签收效力的）件号，箱单再打印仍可追溯；
- 已出箱归档的箱单保留原件号与实物内容，重复打印指向同一份原凭据；
- 同一件号重复签收只生效一次，库房与实验室按同一份交割结果登记。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

PACKAGE_MODULE = "sample_delivery_package"
ITEM_MODULE = "sample_delivery_item"
RECEIPT_MODULE = "sample_delivery_receipt"

VALID_LABS = ("甲室", "乙室")

# 交割件在封包内的状态
ITEM_PENDING = "待交接"      # 已封包、未出箱，无件号、不可签收
ITEM_WITHDRAWN = "已撤出"    # 封包中撤出，未取得件号
ITEM_DISPATCHED = "已交运"   # 已出箱，持有件号，可签收
ITEM_RETURNED = "已退运"     # 出箱后退运，件号保留但不可签收
ITEM_RECEIVED = "已签收"     # 实验室已凭件号签收


class DeliveryError(Exception):
    """领域校验失败，路由层转成 ok=False 的统一响应。"""


class SampleDeliveryService(BaseModuleService):
    MODULE = PACKAGE_MODULE
    ENTITY = "送检交割封包"
    OPERATION_TERM = "封包"
    LIST_FIELDS = ["封包编号", "目的实验室", "库管员", "封包日期", "出箱日期", "备注说明"]
    REQUIRED_FIELDS = ["目的实验室", "库管员"]
    STATUS_ORDER = ["封包中", "已出箱", "已归档"]
    ACTION_RULES: dict[str, str] = {}

    # ------------------------------------------------------------------
    # 基础查询
    # ------------------------------------------------------------------
    def _packages(self) -> list[dict[str, Any]]:
        return store.rows(PACKAGE_MODULE)

    def _items(self) -> list[dict[str, Any]]:
        return store.rows(ITEM_MODULE)

    def _receipts(self) -> list[dict[str, Any]]:
        return store.rows(RECEIPT_MODULE)

    def _find_package(self, package_id: int) -> dict[str, Any]:
        package = store.find(PACKAGE_MODULE, package_id)
        if package is None:
            raise DeliveryError(f"送检交割封包 {package_id} 不存在或已删除")
        return package

    def _package_items(self, package_id: int) -> list[dict[str, Any]]:
        return [it for it in self._items() if it["package_id"] == package_id]

    def list_packages(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(self._packages())
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [r for r in rows
                        if expected.casefold() in str(r.get(field, "")).casefold()]
        if keyword:
            rows = [r for r in rows
                    if keyword.casefold() in str(r.get("封包编号", "")).casefold()]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    # ------------------------------------------------------------------
    # 封包：整批样品封成一箱
    # ------------------------------------------------------------------
    def create_package(self, values: dict[str, Any]) -> dict[str, Any]:
        lab = str(values.get("目的实验室") or "").strip()
        keeper = str(values.get("库管员") or "").strip()
        sample_nos = values.get("样品编号列表") or []
        if isinstance(sample_nos, str):
            sample_nos = [s.strip() for s in sample_nos.replace("，", ",").split(",") if s.strip()]
        if not lab:
            raise DeliveryError("缺少必填字段：目的实验室")
        if not keeper:
            raise DeliveryError("缺少必填字段：库管员")
        if not sample_nos:
            raise DeliveryError("至少封入一件已入库样品")

        with store.locked("sample_delivery"):
            # 已在未完结封包里的实物不能重复封入
            bound = {
                it["样品编号"]
                for it in self._items()
                if it["状态"] in (ITEM_PENDING, ITEM_DISPATCHED, ITEM_RECEIVED)
            }
            registry_rows = store.rows("sample_registry")
            today = date.today().isoformat()
            seq = len(self._packages()) + 1
            package_id = max((int(p["id"]) for p in self._packages()), default=0) + 1
            package = {
                "id": package_id,
                "封包编号": f"PK-{today.replace('-', '')}-{seq:03d}",
                "目的实验室": lab,
                "库管员": keeper,
                "封包日期": today,
                "出箱日期": None,
                "归档日期": None,
                "箱单版本": 0,
                "打印次数": 0,
                "备注说明": values.get("备注说明") or "",
                "status": "封包中",
                "pending": True,
                "abnormal": False,
            }
            self._packages().append(package)

            item_id = max((int(i["id"]) for i in self._items()), default=0)
            for sample_no in sample_nos:
                if sample_no in bound:
                    raise DeliveryError(
                        f"样品「{sample_no}」已在未完结封包中，不能重复封入")
                sample = next((r for r in registry_rows if r.get("样品编号") == sample_no), None)
                if sample is None:
                    raise DeliveryError(f"样品「{sample_no}」未在样品登记簿中登记，不能封包")
                if sample.get("status") != "已入库":
                    raise DeliveryError(
                        f"样品「{sample_no}」当前状态为{sample.get('status', '未知')}，"
                        "只有已入库样品才能整批封包")
                item_id += 1
                self._items().append({
                    "id": item_id,
                    "package_id": package_id,
                    "封包编号": package["封包编号"],
                    "目的实验室": lab,
                    "样品编号": sample_no,
                    "样品类型": sample.get("样品类型", ""),
                    "状态": ITEM_PENDING,
                    "交割件号": None,
                    "可签收": False,
                    "退运方": None,
                    "退运原因": None,
                    "变动时间": today,
                    "事件": [{"时间": today, "动作": "整批封包", "说明": f"由库管员{keeper}封入{lab}箱"}],
                })
            return dict(package)

    # ------------------------------------------------------------------
    # 封包中撤出：迟到的退运决定，撤出件不取得件号
    # ------------------------------------------------------------------
    def withdraw_item(self, package_id: int, sample_no: str,
                      return_party: str, reason: str = "") -> dict[str, Any]:
        with store.locked("sample_delivery"):
            package = self._find_package(package_id)
            if package["status"] != "封包中":
                raise DeliveryError(
                    f"封包{package['封包编号']}已{package['status']}，封包中撤出仅在出箱确认前可用")
            item = self._find_item(package_id, sample_no)
            if item["状态"] != ITEM_PENDING:
                raise DeliveryError(
                    f"样品「{sample_no}」当前为{item['状态']}，不能从封包中撤出")
            today = date.today().isoformat()
            item["状态"] = ITEM_WITHDRAWN
            item["可签收"] = False
            item["退运方"] = return_party
            item["退运原因"] = reason or "封包阶段退运"
            item["变动时间"] = today
            item["事件"].append({
                "时间": today, "动作": "封包中撤出",
                "说明": f"退运由{return_party}办理：{item['退运原因']}",
            })
            package["abnormal"] = True
            return dict(item)

    # ------------------------------------------------------------------
    # 出箱确认：为每件实物打印交割件号，箱单生效
    # ------------------------------------------------------------------
    def confirm_dispatch(self, package_id: int) -> dict[str, Any]:
        with store.locked("sample_delivery"):
            package = self._find_package(package_id)
            if package["status"] != "封包中":
                raise DeliveryError(
                    f"封包{package['封包编号']}已{package['status']}，不能重复确认出箱")
            items = self._package_items(package_id)
            handover = [it for it in items if it["状态"] == ITEM_PENDING]
            if not handover:
                raise DeliveryError("封包内已无待交接实物，不能确认出箱")
            today = date.today().isoformat()
            seq = 0
            for item in items:
                if item["状态"] != ITEM_PENDING:
                    # 撤出件不取得件号，后续再打印箱单仍能看到它的退运去向
                    continue
                seq += 1
                piece_no = f"W{seq}"
                item["交割件号"] = piece_no
                item["状态"] = ITEM_DISPATCHED
                item["可签收"] = True
                item["变动时间"] = today
                item["事件"].append({
                    "时间": today, "动作": "出箱确认",
                    "说明": f"库管员确认出箱，打印交割件号{piece_no}，目的实验室{package['目的实验室']}",
                })
                sample = store.find_one_by(
                    "sample_registry", "样品编号", item["样品编号"])
                if sample is not None:
                    sample["status"] = "已移交"
                    sample["pending"] = False
                    sample["存放位置"] = f"在途→{package['目的实验室']}"
            package["status"] = "已出箱"
            package["pending"] = False
            package["出箱日期"] = today
            package["箱单版本"] = 1
            package["打印次数"] = 1
            return dict(package)

    # ------------------------------------------------------------------
    # 出箱后退运登记：件号保留、实物内容保留，但件号失效不可签收
    # ------------------------------------------------------------------
    def register_return(self, package_id: int, sample_no: str,
                        return_party: str, reason: str = "") -> dict[str, Any]:
        with store.locked("sample_delivery"):
            package = self._find_package(package_id)
            if package["status"] not in ("已出箱", "已归档"):
                raise DeliveryError("封包尚未确认出箱，封包阶段请使用“封包中撤出”")
            item = self._find_item(package_id, sample_no)
            if item["状态"] == ITEM_RECEIVED:
                raise DeliveryError(
                    f"件号{item['交割件号']}已被实验室签收，不能再登记退运")
            if item["状态"] == ITEM_RETURNED:
                raise DeliveryError(f"样品「{sample_no}」已登记退运，请勿重复登记")
            if item["状态"] != ITEM_DISPATCHED:
                raise DeliveryError(
                    f"样品「{sample_no}」状态为{item['状态']}，未交运实物不能登记退运")
            today = date.today().isoformat()
            item["状态"] = ITEM_RETURNED
            item["可签收"] = False
            item["退运方"] = return_party
            item["退运原因"] = reason or "出箱后退运"
            item["变动时间"] = today
            item["事件"].append({
                "时间": today, "动作": "登记退运",
                "说明": f"原件号{item['交割件号']}保留并失效，退运由{return_party}办理：{item['退运原因']}",
            })
            sample = store.find_one_by("sample_registry", "样品编号", sample_no)
            if sample is not None:
                sample["备注说明"] = (
                    f"{sample.get('备注说明') or ''}｜已退运，退运方：{return_party}").strip("｜")
            package["abnormal"] = True
            # 退运登记后再打印的箱单仍是同一份原凭据，只是版本递增留痕
            package["箱单版本"] = int(package.get("箱单版本") or 0) + 1
            return dict(item)

    def archive_package(self, package_id: int) -> dict[str, Any]:
        with store.locked("sample_delivery"):
            package = self._find_package(package_id)
            if package["status"] != "已出箱":
                raise DeliveryError(f"封包{package['封包编号']}当前为{package['status']}，仅已出箱封包可归档")
            package["status"] = "已归档"
            package["归档日期"] = date.today().isoformat()
            return dict(package)

    # ------------------------------------------------------------------
    # 箱单：打印/查询同一份原凭据，归档后保留原件号与实物内容
    # ------------------------------------------------------------------
    def print_manifest(self, package_id: int) -> dict[str, Any]:
        with store.locked("sample_delivery"):
            package = self._find_package(package_id)
            package["打印次数"] = int(package.get("打印次数") or 0) + 1
            return self._manifest_document(package)

    def get_manifest(self, package_id: int) -> dict[str, Any]:
        with store.locked("sample_delivery"):
            package = self._find_package(package_id)
            return self._manifest_document(package)

    def _manifest_document(self, package: dict[str, Any]) -> dict[str, Any]:
        items = self._package_items(int(package["id"]))
        lines = []
        for item in items:
            lines.append({
                "样品编号": item["样品编号"],
                "实物内容": item["样品类型"],
                "交割件号": item["交割件号"] or "未取得件号",
                "当前状态": item["状态"],
                "能否签收": "可签收" if item["可签收"] else "不可签收",
                "是否已交运": "是" if item["状态"] in (
                    ITEM_DISPATCHED, ITEM_RETURNED, ITEM_RECEIVED) else "否",
                "退运办理方": item["退运方"] or "—",
                "退运原因": item["退运原因"] or "—",
                "事件": list(item["事件"]),
            })
        return {
            "凭据类型": "送检交割箱单",
            "封包编号": package["封包编号"],
            "目的实验室": package["目的实验室"],
            "库管员": package["库管员"],
            "封包日期": package["封包日期"],
            "出箱日期": package["出箱日期"],
            "箱单状态": package["status"],
            "箱单版本": package["箱单版本"],
            "累计打印次数": package["打印次数"],
            "实物明细": lines,
        }

    # ------------------------------------------------------------------
    # 件号追踪：同号件跨室可查，用于判断能否签收与退运去向
    # ------------------------------------------------------------------
    def track_piece(self, piece_no: str) -> dict[str, Any]:
        piece_no = piece_no.strip().upper()
        matches = [it for it in self._items()
                   if (it.get("交割件号") or "").upper() == piece_no]
        if not matches:
            raise DeliveryError(
                f"交割件号「{piece_no}」不存在：待交接或未确认出箱的样品不会取得可签收件号")
        return {
            "交割件号": piece_no,
            "命中条数": len(matches),
            "明细": [self._item_view(it) for it in matches],
        }

    def _item_view(self, item: dict[str, Any]) -> dict[str, Any]:
        package = store.find_one_by(PACKAGE_MODULE, "id", item["package_id"])
        receipts = [r for r in self._receipts() if r["item_id"] == item["id"]]
        view = {k: v for k, v in item.items() if k != "事件"}
        view["封包状态"] = package["status"] if package else None
        view["签收记录"] = [dict(r) for r in receipts]
        return view

    # ------------------------------------------------------------------
    # 实验室收样：凭件号登记签收，跨室拒绝、退运拒绝、重复只生效一次
    # ------------------------------------------------------------------
    def receive_piece(
        self,
        piece_no: str,
        lab: str,
        receiver: str,
        *,
        analysis_request_id: int | None = None,
        package_no: str | None = None,
    ) -> dict[str, Any]:
        piece_no = piece_no.strip().upper()
        lab = lab.strip()
        receiver = receiver.strip()
        if not lab or not receiver:
            raise DeliveryError("接收实验室与接收人为必填项")

        with store.locked("sample_delivery"):
            same_no = [it for it in self._items()
                       if (it.get("交割件号") or "").upper() == piece_no]
            if not same_no:
                raise DeliveryError(
                    f"交割件号「{piece_no}」不存在或不是可签收件号"
                    "（待交接、封包中撤出的样品没有件号）")

            lab_items = [it for it in same_no if it["目的实验室"] == lab]
            if package_no:
                lab_items = [it for it in lab_items if it["封包编号"] == package_no]
            other_labs = sorted({it["目的实验室"] for it in same_no
                                 if it["目的实验室"] != lab})
            if not lab_items:
                raise DeliveryError(
                    f"拒绝跨室签收：件号{piece_no}属于{'、'.join(other_labs)}的箱单，"
                    f"与接收实验室{lab}不匹配")
            if len(lab_items) > 1:
                raise DeliveryError(
                    f"{lab}存在多件{piece_no}，请补充封包编号后再签收")
            item = lab_items[0]
            package = self._find_package(int(item["package_id"]))

            existing = next((r for r in self._receipts() if r["item_id"] == item["id"]), None)
            if existing is not None:
                # 重复提交交割件号只生效一次，库房及实验室按同一份交割结果登记
                return {
                    "重复提交": True,
                    "消息": f"件号{piece_no}已登记签收，重复提交只生效一次",
                    "签收记录": dict(existing),
                    "交割件": self._item_view(item),
                    "箱单进度": self.package_progress(int(package["id"])),
                }

            if item["状态"] == ITEM_RETURNED:
                raise DeliveryError(
                    f"件号{piece_no}已登记退运，不能签收；退运由{item['退运方']}办理"
                    f"（原因：{item['退运原因']}）")
            if item["状态"] in (ITEM_PENDING, ITEM_WITHDRAWN) or not item.get("可签收"):
                raise DeliveryError(
                    f"件号{piece_no}对应实物尚未交运（{item['状态']}），不能签收")
            if item["状态"] != ITEM_DISPATCHED:
                raise DeliveryError(f"件号{piece_no}当前状态为{item['状态']}，不能签收")

            today = date.today().isoformat()
            receipt_id = max((int(r["id"]) for r in self._receipts()), default=0) + 1
            receipt = {
                "id": receipt_id,
                "item_id": item["id"],
                "封包编号": item["封包编号"],
                "交割件号": piece_no,
                "样品编号": item["样品编号"],
                "签收实验室": lab,
                "接收人": receiver,
                "签收时间": today,
                "关联分析申请": analysis_request_id,
                "幂等键": f"receive:{item['id']}",
            }
            self._receipts().append(receipt)
            item["状态"] = ITEM_RECEIVED
            item["可签收"] = False
            item["变动时间"] = today
            item["事件"].append({
                "时间": today, "动作": "实验室签收",
                "说明": f"{lab}接收人{receiver}凭{piece_no}登记签收",
            })

            if analysis_request_id is not None:
                req = store.find("analysis_request", int(analysis_request_id))
                if req is not None:
                    req["交割件号"] = piece_no
                    req["签收实验室"] = lab
                    req["签收状态"] = "已签收"
                    req["签收时间"] = today

            return {
                "重复提交": False,
                "消息": f"件号{piece_no}签收成功，对应样品{item['样品编号']}",
                "签收记录": receipt,
                "交割件": self._item_view(item),
                "箱单进度": self.package_progress(int(package["id"])),
            }

    # ------------------------------------------------------------------
    # 库管核对：箱中还有几件未收到
    # ------------------------------------------------------------------
    def package_progress(self, package_id: int) -> dict[str, Any]:
        with store.locked("sample_delivery"):
            package = self._find_package(package_id)
            items = self._package_items(package_id)
            numbered = [it for it in items if it.get("交割件号")]
            return {
                "封包编号": package["封包编号"],
                "目的实验室": package["目的实验室"],
                "箱单状态": package["status"],
                "封包件数": len(items),
                "已出箱件数": len(numbered),
                "已签收件数": sum(1 for it in numbered if it["状态"] == ITEM_RECEIVED),
                "待签收件数": sum(1 for it in numbered if it["状态"] == ITEM_DISPATCHED),
                "已退运件数": sum(1 for it in numbered if it["状态"] == ITEM_RETURNED),
                "封包中撤出件数": sum(1 for it in items if it["状态"] == ITEM_WITHDRAWN),
                "未收到件号": [it["交割件号"] for it in numbered
                          if it["状态"] == ITEM_DISPATCHED],
            }

    def _find_item(self, package_id: int, sample_no: str) -> dict[str, Any]:
        for item in self._package_items(package_id):
            if item["样品编号"] == sample_no:
                return item
        raise DeliveryError(
            f"封包 {package_id} 中没有样品「{sample_no}」，请核对箱单实物内容")

    def domain_snapshot(self) -> dict[str, Any]:
        packages = self._packages()
        items = self._items()
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": "送检交割箱单",
            "count": len(packages),
            "by_status": {
                status: sum(1 for p in packages if p.get("status") == status)
                for status in self.STATUS_ORDER
            },
            "abnormal": sum(1 for p in packages if p.get("abnormal")),
            "items_total": len(items),
            "items_receivable": sum(1 for it in items if it.get("可签收")),
            "items_received": sum(1 for it in items if it["状态"] == ITEM_RECEIVED),
            "items_returned": sum(1 for it in items if it["状态"] == ITEM_RETURNED),
            "rows": [dict(r) for r in packages],
        }

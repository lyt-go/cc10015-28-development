"""分析申请领域服务：批准分析前需校验样品登记模块中对应样品是否已入库。

收样请求关联送检交割文件中的实际交割件号：实验员录入件号时，
签收登记统一委托给送检交割领域服务；同一件号再次录入能查到原签收记录，
库管可据此核对箱中还有几件未收到。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.sample_delivery import (
    ITEM_RECEIVED,
    ITEM_MODULE,
    RECEIPT_MODULE,
    DeliveryError,
    SampleDeliveryService,
)
from app.store import store


class AnalysisRequestService(BaseModuleService):
    MODULE = "analysis_request"
    ENTITY = "分析申请单"
    OPERATION_TERM = "提交申请"
    LIST_FIELDS = [
        "申请样品", "分析项目", "分析方法", "预期周期", "申请人", "审批人",
        "申请日期", "交割件号", "签收实验室", "签收状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["申请样品", "分析项目", "分析方法"]
    STATUS_ORDER = ["草稿", "已提交", "已批准", "已驳回"]
    ACTION_RULES = {"提交申请": "已提交", "批准分析": "已批准", "驳回申请": "已驳回"}
    NEGATIVE_ACTIONS = ["驳回申请"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 幂等检查
        idempotent_key = f"{self.MODULE}:{entry_id}:{action}"
        if store.is_idempotent(idempotent_key):
            return None, f"动作「{action}」已执行，请勿重复操作"

        # 批准分析前校验样品是否已入库
        if action == "批准分析":
            sample_name = entry.get("申请样品", "")
            registry_rows = store.find_by("sample_registry", "样品编号", sample_name)
            if registry_rows:
                sample = registry_rows[0]
                if sample.get("status") not in ("已入库", "已移交"):
                    return None, f"样品「{sample_name}」尚未入库（当前状态：{sample.get('status', '未知')}），不能批准分析申请"
            # 如果样品不在登记簿中，也允许批准（可能是其他来源的样品）

        old_status = entry.get("status")
        entry["status"] = target
        entry["pending"] = target in ("草稿", "已提交")
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS

        store.mark_idempotent(idempotent_key)

        return entry, f"{self.ENTITY}已{action}"

    # ------------------------------------------------------------------
    # 收样请求：分析申请关联送检交割文件中的实际件号
    # ------------------------------------------------------------------
    def receive_sample(
        self,
        entry_id: int,
        piece_no: str,
        lab: str,
        receiver: str,
    ) -> dict[str, Any]:
        """实验员在分析申请中录入交割件号并登记签收。

        签收规则全部由送检交割服务持有（跨室拒绝、退运拒绝、幂等），
        本服务只负责把申请单与实际件号、原签收记录关联起来。
        """
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            raise DeliveryError(f"{self.ENTITY} {entry_id} 不存在或已归档")
        if not str(piece_no or "").strip():
            raise DeliveryError("请录入送检交割文件中的交割件号")

        delivery = SampleDeliveryService()
        result = delivery.receive_piece(
            piece_no=piece_no,
            lab=lab,
            receiver=receiver,
            analysis_request_id=entry_id,
        )
        # 即使是重复提交，也把申请单指向同一份原签收凭据
        receipt = result["签收记录"]
        entry["交割件号"] = receipt["交割件号"]
        entry["签收实验室"] = receipt["签收实验室"]
        entry["签收状态"] = "已签收"
        entry["签收时间"] = receipt["签收时间"]
        result["分析申请单"] = dict(entry)
        return result

    def lookup_piece(self, piece_no: str, lab: str) -> dict[str, Any]:
        """实验员再次录入同一件号时，查得到原签收与当前交割状态。"""
        piece_no = str(piece_no or "").strip().upper()
        lab = str(lab or "").strip()
        items = [
            it for it in store.rows(ITEM_MODULE)
            if (it.get("交割件号") or "").upper() == piece_no
        ]
        if not items:
            raise DeliveryError(
                f"交割件号「{piece_no}」不存在：待交接或没有出箱确认的样品不会取得可签收件号")
        lab_items = [it for it in items if it["目的实验室"] == lab]
        if not lab_items:
            others = sorted({it["目的实验室"] for it in items})
            raise DeliveryError(
                f"拒绝跨室查询：件号{piece_no}属于{'、'.join(others)}的箱单，与{lab}不匹配")
        if len(lab_items) > 1:
            raise DeliveryError(f"{lab}存在多件{piece_no}，请补充封包编号")
        item = lab_items[0]
        receipts = [dict(r) for r in store.rows(RECEIPT_MODULE) if r["item_id"] == item["id"]]
        linked_requests = [
            {"分析申请id": r.get("关联分析申请"), "签收时间": r.get("签收时间"), "接收人": r.get("接收人")}
            for r in receipts if r.get("关联分析申请") is not None
        ]
        return {
            "交割件号": piece_no,
            "样品编号": item["样品编号"],
            "封包编号": item["封包编号"],
            "目的实验室": item["目的实验室"],
            "当前状态": item["状态"],
            "能否签收": item["状态"] != ITEM_RECEIVED and bool(item.get("可签收")),
            "退运办理方": item.get("退运方"),
            "退运原因": item.get("退运原因"),
            "原签收记录": receipts,
            "关联分析申请": linked_requests,
        }

"""送检交割路由：封包、撤出、出箱、退运、箱单打印、件号追踪与实验室签收。

通用资源路由只承载列表/登记/动作；交割业务有独立凭据语义，
在这里显式建模，状态流转判断全部放在 services 层。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.schemas import ActionResult, PageResult
from app.services.analysis_request import AnalysisRequestService
from app.services.sample_delivery import DeliveryError, SampleDeliveryService
from app.store import store

router = APIRouter(prefix="/api/sample-delivery", tags=["送检交割"])

service = SampleDeliveryService()


class PackagePayload(BaseModel):
    目的实验室: str
    库管员: str
    样品编号列表: list[str] = Field(default_factory=list)
    备注说明: str | None = None


class WithdrawPayload(BaseModel):
    样品编号: str
    退运办理方: str
    退运原因: str | None = None


class ReturnPayload(BaseModel):
    样品编号: str
    退运办理方: str
    退运原因: str | None = None


class ReceivePayload(BaseModel):
    交割件号: str
    签收实验室: str
    接收人: str
    封包编号: str | None = None


class AnalysisReceivePayload(BaseModel):
    交割件号: str
    签收实验室: str
    接收人: str


def _fail(exc: DeliveryError) -> ActionResult:
    return ActionResult(ok=False, message=str(exc))


@router.get("/packages", response_model=PageResult[dict])
def list_packages(
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    目的实验室: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    filters = {"目的实验室": 目的实验室} if 目的实验室 else None
    items, total = service.list_packages(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.post("/packages", response_model=ActionResult)
def create_package(payload: PackagePayload) -> ActionResult:
    try:
        package = service.create_package(payload.model_dump())
    except DeliveryError as exc:
        return _fail(exc)
    return ActionResult(ok=True, message=f"整批样品已封包：{package['封包编号']}", entry=package)


@router.post("/packages/{package_id}/withdraw", response_model=ActionResult)
def withdraw_item(package_id: int, payload: WithdrawPayload) -> ActionResult:
    try:
        item = service.withdraw_item(
            package_id, payload.样品编号, payload.退运办理方, payload.退运原因 or "")
    except DeliveryError as exc:
        return _fail(exc)
    return ActionResult(ok=True, message=f"样品{payload.样品编号}已从封包撤出，未取得件号", entry=item)


@router.post("/packages/{package_id}/dispatch", response_model=ActionResult)
def confirm_dispatch(package_id: int) -> ActionResult:
    try:
        package = service.confirm_dispatch(package_id)
    except DeliveryError as exc:
        return _fail(exc)
    return ActionResult(ok=True, message="出箱已确认，已为每件实物打印交割件号", entry=package)


@router.post("/packages/{package_id}/returns", response_model=ActionResult)
def register_return(package_id: int, payload: ReturnPayload) -> ActionResult:
    try:
        item = service.register_return(
            package_id, payload.样品编号, payload.退运办理方, payload.退运原因 or "")
    except DeliveryError as exc:
        return _fail(exc)
    return ActionResult(
        ok=True,
        message=f"已登记退运，原件号{item['交割件号']}保留但不可签收，退运由{payload.退运办理方}办理",
        entry=item,
    )


@router.post("/packages/{package_id}/archive", response_model=ActionResult)
def archive_package(package_id: int) -> ActionResult:
    try:
        package = service.archive_package(package_id)
    except DeliveryError as exc:
        return _fail(exc)
    return ActionResult(ok=True, message="箱单已归档，原件号与实物内容保留", entry=package)


@router.get("/packages/{package_id}/manifest")
def get_manifest(package_id: int) -> dict[str, Any]:
    try:
        return service.get_manifest(package_id)
    except DeliveryError as exc:
        return {"ok": False, "message": str(exc)}


@router.post("/packages/{package_id}/manifest/print")
def print_manifest(package_id: int) -> dict[str, Any]:
    try:
        document = service.print_manifest(package_id)
    except DeliveryError as exc:
        return {"ok": False, "message": str(exc)}
    document["ok"] = True
    document["message"] = "箱单已打印，重复打印仍指向同一份原凭据"
    return document


@router.get("/packages/{package_id}/progress")
def package_progress(package_id: int) -> dict[str, Any]:
    try:
        return service.package_progress(package_id)
    except DeliveryError as exc:
        return {"ok": False, "message": str(exc)}


@router.get("/pieces/{piece_no}")
def track_piece(piece_no: str, lab: str | None = Query(default=None)) -> dict[str, Any]:
    try:
        result = service.track_piece(piece_no)
    except DeliveryError as exc:
        return {"ok": False, "message": str(exc)}
    if lab:
        result["提示"] = (
            "同号件按实验室隔离，签收时必须与目的实验室一致，否则拒绝跨室签收")
    return result


@router.post("/receive", response_model=ActionResult)
def receive_piece(payload: ReceivePayload) -> ActionResult:
    try:
        result = service.receive_piece(
            piece_no=payload.交割件号,
            lab=payload.签收实验室,
            receiver=payload.接收人,
            package_no=payload.封包编号,
        )
    except DeliveryError as exc:
        return _fail(exc)
    return ActionResult(ok=True, message=result["消息"], entry=result)


@router.post("/analysis-requests/{entry_id}/receive", response_model=ActionResult)
def receive_for_analysis(entry_id: int, payload: AnalysisReceivePayload) -> ActionResult:
    """分析申请的收样请求：录入实际交割件号并登记签收。"""
    if store.find("analysis_request", entry_id) is None:
        return ActionResult(ok=False, message=f"分析申请单 {entry_id} 不存在或已归档")
    try:
        result = AnalysisRequestService().receive_sample(
            entry_id, payload.交割件号, payload.签收实验室, payload.接收人)
    except DeliveryError as exc:
        return _fail(exc)
    return ActionResult(ok=True, message=result["消息"], entry=result)


@router.get("/analysis-requests/{entry_id}/pieces/{piece_no}")
def lookup_piece_for_analysis(entry_id: int, piece_no: str, lab: str) -> dict[str, Any]:
    try:
        return AnalysisRequestService().lookup_piece(piece_no, lab)
    except DeliveryError as exc:
        return {"ok": False, "message": str(exc)}

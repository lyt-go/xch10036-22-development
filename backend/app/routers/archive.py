"""发布存档与补发复核 HTTP 接口（``/api/archive/*``）。

路由在 ``app.routers`` 汇总时先于通用资源路由注册，因此
``/api/archive/...`` 不会被 ``/api/{module}`` 动态路由吞掉。
所有业务规则仍只在 ``ReleaseArchiveService`` 内，路由层只做参数搬运与
错误到 HTTP 状态码的映射。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.release_archive import ArchiveError, archive_service

router = APIRouter(prefix="/api/archive", tags=["发布存档与补发复核"])


# ----- 请求体契约 -----

class ArchiveCreateBody(BaseModel):
    bridge_ref: str | None = None
    bridge_code: str | None = None
    bridge_name: str | None = None
    prediction_no: str | None = None
    prediction_id: int | None = None
    evidence_nos: list[str] | None = None
    idempotency_key: str | None = None
    actor: str = "u_lin"
    delivery: str = "delivered"  # delivered | lost
    remark: str | None = None


class QueryModeBody(BaseModel):
    mode: str
    actor: str = "system"


class DeliveryBody(BaseModel):
    delivered: bool = True
    actor: str = "system"


class EvidenceCorrectBody(BaseModel):
    temperature_c: float
    actor: str = "u_zhou"
    reason: str = "传感器标定修正"
    verifier: str | None = "u_zhao"
    verify: bool = True


class EvidenceVerifyBody(BaseModel):
    verifier: str = "u_zhao"
    note: str | None = None


class PendingVerifyBody(BaseModel):
    actor: str = "u_li"
    decision: str = "pass"  # pass | fail
    note: str | None = None


class CaseStartBody(BaseModel):
    archive_no: str | None = None
    archive_id: int | None = None
    kind: str = "reissue_21"
    bridge_ref: str | None = None
    original_report_no: str | None = None
    idempotency_key: str | None = None
    initiator: str = "u_lin"


class ApplicationBody(BaseModel):
    app_type: str
    actor: str = "u_lin"
    election: str | None = None
    evidence_no: str | None = None
    temperature_c: float | None = None
    reading_text: str | None = None
    verified: bool | None = None
    note: str | None = None


class ReviewBody(BaseModel):
    reviewer_id: str
    decision: str = "approve"
    note: str | None = None
    election: str | None = None
    usable_for_new_conclusion: bool | None = None
    idempotency_key: str | None = None


class ReconfirmBody(BaseModel):
    actor: str = "u_zhao"
    note: str | None = None


def _call(fn, *args, **kwargs) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except ArchiveError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "message": exc.message, "details": exc.details},
        ) from exc


# ----- 总览 / 系统状态 -----

@router.get("")
def archive_root() -> dict[str, Any]:
    """子系统入口：状态、计数与标准场景指引。"""
    state = archive_service.get_system_state()
    return {
        "ok": True,
        "service": "release_archive",
        "description": "发布存档、待归档清单、温度更正、补发复核与重新确认",
        "state": state,
        "entrypoints": {
            "archives": "/api/archive/archives",
            "pending": "/api/archive/pending",
            "cases": "/api/archive/cases",
            "scenario_doc": "/workspace/backend/ARCHIVE_WORKFLOW.md",
        },
    }


@router.get("/overview")
def archive_overview() -> dict[str, Any]:
    return {"ok": True, "state": archive_service.get_system_state()}


@router.post("/scenario/reset")
def reset_scenario() -> dict[str, Any]:
    """恢复标准复核场景初始数据（演示 / 评测重放用，仅清 arc_* 表）。"""
    archive_service.reset_scenario()
    archive_service.set_query_mode("normal", actor="system")
    return {"ok": True, "state": archive_service.get_system_state()}


@router.get("/system/state")
def system_state() -> dict[str, Any]:
    return {"ok": True, "state": archive_service.get_system_state()}


@router.post("/system/query-mode")
def set_query_mode(body: QueryModeBody) -> dict[str, Any]:
    return {"ok": True, "state": _call(
        archive_service.set_query_mode, body.mode, body.actor)}


# ----- 桥梁 / 预测 / 证据 -----

@router.get("/bridges")
def list_bridges() -> dict[str, Any]:
    return {"ok": True, "items": archive_service.list_bridges()}


@router.get("/predictions")
def list_predictions(bridge: str | None = None, status: str | None = None) -> dict[str, Any]:
    return {"ok": True, "items": _call(
        archive_service.list_predictions, bridge, status)}


@router.get("/evidence")
def list_evidence(bridge: str | None = None) -> dict[str, Any]:
    return {"ok": True, "items": _call(archive_service.list_evidence, bridge)}


@router.get("/evidence/{evidence_no}")
def get_evidence(evidence_no: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.get_evidence, evidence_no)}


@router.post("/evidence/{evidence_no}/correct")
def correct_evidence(evidence_no: str, body: EvidenceCorrectBody) -> dict[str, Any]:
    return {"ok": True, "item": _call(
        archive_service.correct_evidence,
        evidence_no, body.temperature_c,
        actor=body.actor, reason=body.reason,
        verifier=body.verifier, verify=body.verify)}


@router.post("/evidence/{evidence_no}/verify")
def verify_evidence(evidence_no: str, body: EvidenceVerifyBody) -> dict[str, Any]:
    return {"ok": True, "item": _call(
        archive_service.verify_evidence, evidence_no,
        verifier=body.verifier, note=body.note)}


# ----- 发布存档 -----

@router.post("/archives")
def create_archive(body: ArchiveCreateBody) -> dict[str, Any]:
    return _call(
        archive_service.create_archive,
        bridge_ref=body.bridge_ref, bridge_code=body.bridge_code,
        bridge_name=body.bridge_name, prediction_no=body.prediction_no,
        prediction_id=body.prediction_id, evidence_nos=body.evidence_nos,
        idempotency_key=body.idempotency_key, actor=body.actor,
        delivery=body.delivery, remark=body.remark,
    )


@router.get("/archives")
def list_archives(bridge: str | None = None, status: str | None = None) -> dict[str, Any]:
    return {"ok": True, "items": _call(
        archive_service.list_archives, bridge, status)}


@router.get("/archives/{archive_no}")
def get_archive(archive_no: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.get_archive, archive_no)}


@router.post("/archives/{archive_no}/delivery")
def mark_delivery(archive_no: str, body: DeliveryBody) -> dict[str, Any]:
    return {"ok": True, "item": _call(
        archive_service.mark_delivery, archive_no,
        delivered=body.delivered, actor=body.actor)}


# ----- 待归档清单 -----

@router.get("/pending")
def list_pending(bridge: str | None = None, status: str | None = None) -> dict[str, Any]:
    return {"ok": True, "items": _call(
        archive_service.list_pending_items, status, bridge)}


@router.get("/pending/{item_no}")
def get_pending(item_no: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.get_pending_item, item_no)}


@router.post("/pending/{item_no}/verify")
def verify_pending(item_no: str, body: PendingVerifyBody) -> dict[str, Any]:
    return {"ok": True, "item": _call(
        archive_service.verify_pending_item, item_no,
        actor=body.actor, decision=body.decision, note=body.note)}


# ----- 资格核对 -----

@router.get("/eligibility")
def eligibility(bridge: str) -> dict[str, Any]:
    return {"ok": True, "eligibility": _call(archive_service.eligibility, bridge)}


# ----- 报告 -----

@router.get("/reports")
def list_reports(bridge: str | None = None) -> dict[str, Any]:
    return {"ok": True, "items": _call(archive_service.list_reports, bridge)}


@router.get("/reports/{report_no}")
def get_report(report_no: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.get_report, report_no)}


# ----- 补发复核案件 -----

@router.post("/cases")
def start_case(body: CaseStartBody) -> dict[str, Any]:
    return _call(
        archive_service.start_case,
        archive_no=body.archive_no, archive_id=body.archive_id, kind=body.kind,
        bridge_ref=body.bridge_ref, original_report_no=body.original_report_no,
        idempotency_key=body.idempotency_key, initiator=body.initiator,
    )


@router.get("/cases")
def list_cases(bridge: str | None = None, kind: str | None = None) -> dict[str, Any]:
    return {"ok": True, "items": _call(archive_service.list_cases, bridge, kind)}


@router.get("/cases/{case_no}")
def get_case(case_no: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.get_case, case_no)}


@router.post("/cases/{case_no}/applications")
def submit_application(case_no: str, body: ApplicationBody) -> dict[str, Any]:
    return _call(
        archive_service.submit_application, case_no, body.app_type,
        actor=body.actor, election=body.election, evidence_no=body.evidence_no,
        temperature_c=body.temperature_c, reading_text=body.reading_text,
        verified=body.verified, note=body.note,
    )


@router.get("/cases/{case_no}/reviewers")
def case_reviewers(case_no: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.list_reviewers, case_no)}


@router.post("/cases/{case_no}/review")
def review_case(case_no: str, body: ReviewBody) -> dict[str, Any]:
    return _call(
        archive_service.review_case,
        case_no=case_no, reviewer_id=body.reviewer_id, decision=body.decision,
        note=body.note, election=body.election,
        usable_for_new_conclusion=body.usable_for_new_conclusion,
        idempotency_key=body.idempotency_key,
    )


# ----- 凭原受理号办理（归档查询不可用时的通道）与核验 -----

@router.get("/acceptances/{accept_no}/verify")
def verify_acceptance(accept_no: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.verify_acceptance, accept_no)}


@router.post("/acceptances/{accept_no}/review")
def review_by_acceptance(accept_no: str, body: ReviewBody) -> dict[str, Any]:
    return _call(
        archive_service.review_case,
        accept_no=accept_no, reviewer_id=body.reviewer_id, decision=body.decision,
        note=body.note, election=body.election,
        usable_for_new_conclusion=body.usable_for_new_conclusion,
        idempotency_key=body.idempotency_key,
    )


@router.get("/receipts/{receipt_no}/verify")
def verify_receipt(receipt_no: str) -> dict[str, Any]:
    return _call(archive_service.verify_receipt, receipt_no)


# ----- 重新确认入口 -----

@router.get("/reconfirm/{token}")
def get_reconfirm(token: str) -> dict[str, Any]:
    return {"ok": True, "item": _call(archive_service.get_reconfirmation, token)}


@router.post("/reconfirm/{token}/confirm")
def confirm_reconfirm(token: str, body: ReconfirmBody) -> dict[str, Any]:
    return _call(
        archive_service.confirm_reconfirmation, token,
        actor=body.actor, note=body.note)


# ----- 事件流 -----

@router.get("/events")
def list_events(entity_no: str | None = None, limit: int = 200) -> dict[str, Any]:
    return {"ok": True, "items": archive_service.list_events(entity_no, limit)}

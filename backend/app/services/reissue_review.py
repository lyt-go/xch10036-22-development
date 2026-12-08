"""补发复核模块的通用资源适配。

完整业务逻辑在 :class:`app.services.release_archive.ReleaseArchiveService`
（模块级单例 ``archive_service``）。本类把补发复核案件暴露到既有统一资源
路由（``/api/reissue_review``），使工作台约定与直接按模块名取用的测试
都能访问同一套状态。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.release_archive import archive_service


class ReissueReviewService(BaseModuleService):
    MODULE = "reissue_review"
    ENTITY = "补发复核"
    LIST_FIELDS = [
        "case_no",
        "accept_no",
        "kind",
        "archive_no",
        "bridge_code",
        "original_report_no",
        "status",
        "initiator",
        "created_at",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["待审核", "审核中", "已复核", "已回执", "待重新确认", "已驳回"]
    ACTION_RULES = {
        "复核通过": "已回执",
        "复核驳回": "已驳回",
        "查询剩余审核人": "查询",
    }

    def list_entries(self, *, filters=None, keyword=None, status=None,
                     page: int = 1, size: int = 20):
        rows = archive_service.list_cases(
            bridge_ref=(filters or {}).get("bridge_code"),
            kind=(filters or {}).get("kind"),
        )
        if status:
            rows = [r for r in rows if r.get("status") == status]
        if keyword:
            kw = keyword.casefold()
            rows = [
                r for r in rows
                if kw in str(r.get("case_no", "")).casefold()
                or kw in str(r.get("accept_no", "")).casefold()
                or kw in str(r.get("archive_no", "")).casefold()
            ]
        total = len(rows)
        start = (page - 1) * size
        page_rows = rows[start:start + size]
        items = [{
            "id": r["id"],
            "case_no": r["case_no"],
            "accept_no": r["accept_no"],
            "kind": r["kind"],
            "archive_no": r["archive_no"] or "",
            "bridge_code": r["bridge_code"],
            "original_report_no": r["original_report_no"] or "",
            "status": r["status"],
            "initiator": r["initiator"],
            "created_at": r["created_at"],
            "remaining_reviewers": [x["user_id"] for x in r["remaining_reviewers"]],
        } for r in page_rows]
        return items, total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = archive_service.repo.fetch_one(
            "SELECT case_no FROM arc_cases WHERE id=?", (entry_id,))
        return archive_service.get_case(row["case_no"]) if row else None

    def create_entry(self, values: dict[str, Any]):
        try:
            result = archive_service.start_case(
                archive_no=values.get("archive_no"),
                kind=values.get("kind", "reissue_21"),
                bridge_ref=values.get("bridge_ref") or values.get("bridge_code"),
                original_report_no=values.get("original_report_no"),
                idempotency_key=values.get("idempotency_key"),
                initiator=values.get("initiator", "u_lin"),
            )
            return result["case"], []
        except Exception as exc:  # ArchiveError
            return None, [getattr(exc, "message", str(exc))]

    def run_action(self, entry_id: int, action: str):
        row = archive_service.repo.fetch_one(
            "SELECT case_no FROM arc_cases WHERE id=?", (entry_id,))
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        case_no = row["case_no"]
        action = action.strip()
        if action in ("复核通过", "复核结论通过"):
            result = archive_service.review_case(
                case_no=case_no, reviewer_id="u_li", decision="approve")
            return result.get("case"), result.get("message", "复核通过")
        if action in ("复核驳回",):
            result = archive_service.review_case(
                case_no=case_no, reviewer_id="u_li", decision="reject",
                note="通用动作驳回")
            return result.get("case"), result.get("message", "复核驳回")
        if action in ("查询剩余审核人", "剩余审核人"):
            return archive_service.list_reviewers(case_no), "已查询剩余审核人"
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

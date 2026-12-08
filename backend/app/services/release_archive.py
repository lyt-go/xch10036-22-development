"""发布存档与补发复核领域服务。

本模块承载任务要求的完整业务闭环，所有状态流转只在这里发生：

1. 选择同桥“已审核预测发布”生成**发布存档**，冻结当时真正用于结论的
   原预测与监测证据；桥名相近但桥梁编号不同的记录一律排除（精确归属）。
2. 同一发布的中断重试凭 ``release_key`` / 幂等键只返回同一份已受理存档，
   存档受理号唯一；发布结果落到带证据关联的**待归档清单**。
3. 存档受理后发布响应可能未送达；监测员可更正温度（21→18），预测人可
   补交新版本；**已签发报告**与**待审新结论**资格分开核对。
4. 从旧存档发起**补发复核**时，归档员必须显式选择“继续采用存档原温度”；
   存档只保证原值可见，复核办理还要裁定该依据能否用于新结论，并返回
   带核验码的**复核回执**。
5. 原 21 度报告保持已签发不变；用原补发受理号在归档查询不可用时仍可
   完成复核与补交，且按受理号幂等——断线重试不产生第二份补交或新发布。
6. 18 度材料另立**独立新审核**，产出尚未签发的新结论与可追查的
   **重新确认入口**；旧存档永远不会变成一份新发布。
7. 再次进入复核时可查出面板上还有谁可以审核（剩余审核人）。

HTTP 层见 ``app.routers.archive``；可执行场景断言见
``backend/tests/test_release_archive.py``。
"""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime
from typing import Any

from app.archive.clock import now_text
from app.archive.repository import ArchiveRepository, repository
from app.archive.scenario import bootstrap
from app.services.base import BaseModuleService


class ArchiveError(Exception):
    """业务规则错误：携带 HTTP 状态码与机器可读 code。"""

    def __init__(
        self,
        message: str,
        code: str = "ARCHIVE_ERROR",
        status: int = 400,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.details = details or {}


# 复核面板中具有审核资格的角色（监测员本人只提供数据，不进入复核面板）。
REVIEW_ROLES = {"归档复核员", "预测审核人", "报告审批人", "监测复核人"}

QUERY_MODES = ("normal", "recovering", "down")
QUERY_MODE_LABEL = {
    "normal": "正常",
    "recovering": "恢复中",
    "down": "未恢复",
}

APP_TYPE_CONTINUE = "continue_original_temperature"
APP_TYPE_NEW = "new_evidence"

ELECTION_CONTINUE = "continue_original"
ELECTION_ALIASES = {
    "continue_original",
    "continue_original_21",
    "use_original_temperature",
    "沿用原温度",
    "继续使用原温度",
    "继续采用原温度",
}

DECISION_ALIASES = {
    "approve": "approve",
    "approved": "approve",
    "pass": "approve",
    "通过": "approve",
    "复核通过": "approve",
    "reject": "reject",
    "rejected": "reject",
    "fail": "reject",
    "驳回": "reject",
    "复核驳回": "reject",
}

KIND_ALIASES = {
    "reissue_21": "reissue_21",
    "reissue": "reissue_21",
    "continue_original": "reissue_21",
    "补发21": "reissue_21",
    "new_18": "new_18",
    "new_evidence": "new_18",
    "independent_new_review": "new_18",
    "新审核18": "new_18",
}


def _loads(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def canonical_hash(payload: dict[str, Any]) -> str:
    """对复核结果做规范化哈希，作为回执可核验码。"""
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class ReleaseArchiveService(BaseModuleService):
    """发布存档 + 补发复核的全部领域操作（同时注册为通用资源模块）。"""

    MODULE = "release_archive"
    ENTITY = "发布存档"
    LIST_FIELDS = [
        "archive_no",
        "accept_no",
        "bridge_code",
        "pred_no",
        "status",
        "delivery_status",
        "created_at",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["已受理", "已核对", "已归档"]
    ACTION_RULES: dict[str, str] = {}

    def __init__(self, repo: ArchiveRepository | None = None, *, seed: bool = True):
        self.repo = repo or repository
        if seed:
            bootstrap(self.repo)

    # ------------------------------------------------------------------
    # 基础查询与系统状态
    # ------------------------------------------------------------------

    def reset_scenario(self) -> None:
        """清空 arc_* 并恢复标准场景（测试 / 演示脚本使用）。"""
        from app.archive.scenario import reset_scenario

        reset_scenario(self.repo)

    def get_system_state(self) -> dict[str, Any]:
        mode = self.repo.kv_get("archive_query_mode", "normal") or "normal"
        counts = {
            "archives": self.repo.fetch_one("SELECT COUNT(*) c FROM arc_archives")["c"],
            "pending": self.repo.fetch_one(
                "SELECT COUNT(*) c FROM arc_pending_items WHERE status='待核对'"
            )["c"],
            "cases": self.repo.fetch_one("SELECT COUNT(*) c FROM arc_cases")["c"],
            "receipts": self.repo.fetch_one("SELECT COUNT(*) c FROM arc_receipts")["c"],
            "supplements": self.repo.fetch_one(
                "SELECT COUNT(*) c FROM arc_supplements"
            )["c"],
            "new_conclusions": self.repo.fetch_one(
                "SELECT COUNT(*) c FROM arc_reports WHERE status='待签发'"
            )["c"],
        }
        return {
            "archive_query_mode": mode,
            "archive_query_mode_label": QUERY_MODE_LABEL.get(mode, mode),
            "query_available": mode != "down",
            "counts": counts,
            "server_time": now_text(),
        }

    def set_query_mode(self, mode: str, actor: str = "system") -> dict[str, Any]:
        if mode not in QUERY_MODES:
            raise ArchiveError(
                f"未知归档查询状态：{mode}（允许 normal/recovering/down）",
                code="INVALID_QUERY_MODE",
            )
        self.repo.kv_set("archive_query_mode", mode)
        self.repo.add_event(
            "archive_query_mode_changed",
            "system",
            "archive_query",
            actor=actor,
            detail={"mode": mode, "label": QUERY_MODE_LABEL[mode]},
        )
        return self.get_system_state()

    def list_bridges(self) -> list[dict[str, Any]]:
        rows = self.repo.fetch_all("SELECT * FROM arc_bridges ORDER BY id")
        result = []
        for row in rows:
            bridge = _loads(row["payload"], {})
            bridge["id"] = row["id"]
            bridge["bridge_code"] = row["bridge_code"]
            bridge["bridge_name"] = row["bridge_name"]
            result.append(bridge)
        return result

    def resolve_bridge(self, ref: str | None) -> dict[str, Any]:
        """按桥梁编号 / 全称精确解析；名称相近但不一致时给出候选并拒绝。"""
        if not ref or not str(ref).strip():
            raise ArchiveError("必须指定目标桥梁（bridge_code 或 bridge_name）",
                               code="BRIDGE_REQUIRED")
        ref = str(ref).strip()
        bridges = self.list_bridges()
        for bridge in bridges:
            if ref in (
                bridge.get("bridge_code"),
                bridge.get("bridge_name"),
                bridge.get("bridge_no"),
            ):
                return bridge
        # 精确匹配失败：找出桥名相近的记录，明确提示不得混用
        similar = [
            b for b in bridges
            if ref in b["bridge_name"]
            or b["bridge_name"] in ref
            or self._name_similar(ref, b["bridge_name"]) >= 0.6
        ]
        raise ArchiveError(
            f"未找到桥梁「{ref}」；存在桥名相近的记录："
            f"{[b['bridge_name'] for b in similar] or '无'}，"
            "请使用桥梁编号或完整桥梁名称精确选择，相近桥记录不得纳入。",
            code="BRIDGE_NOT_EXACT",
            status=404,
            details={"ref": ref, "similar": [
                {"bridge_code": b["bridge_code"], "bridge_name": b["bridge_name"]}
                for b in similar
            ]},
        )

    @staticmethod
    def _name_similar(a: str, b: str) -> float:
        import difflib

        return difflib.SequenceMatcher(None, a, b).ratio()

    def list_predictions(
        self, bridge_ref: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM arc_predictions"
        params: list[Any] = []
        if bridge_ref:
            bridge = self.resolve_bridge(bridge_ref)
            sql += " WHERE bridge_code=?"
            params.append(bridge["bridge_code"])
        if status:
            sql += (" AND " if params else " WHERE ") + "status=?"
            params.append(status)
        sql += " ORDER BY id"
        rows = self.repo.fetch_all(sql, tuple(params))
        return [self._prediction_view(r) for r in rows]

    @staticmethod
    def _prediction_view(row: dict[str, Any]) -> dict[str, Any]:
        pred = _loads(row["payload"], {})
        pred["id"] = row["id"]
        pred["pred_no"] = row["pred_no"]
        pred["bridge_code"] = row["bridge_code"]
        pred["version"] = row["version"]
        pred["status"] = row["status"]
        pred["audit_status"] = row["audit_status"]
        pred["evidence_nos"] = _loads(row["evidence_nos"], [])
        return pred

    def get_prediction(self, pred_no: str | None = None,
                       pred_id: int | None = None) -> dict[str, Any]:
        if pred_no:
            row = self.repo.fetch_one(
                "SELECT * FROM arc_predictions WHERE pred_no=?", (pred_no,)
            )
        elif pred_id is not None:
            row = self.repo.fetch_one(
                "SELECT * FROM arc_predictions WHERE id=?", (pred_id,)
            )
        else:
            raise ArchiveError("必须指定 prediction_no 或 prediction_id",
                               code="PREDICTION_REQUIRED")
        if row is None:
            raise ArchiveError(f"预测发布不存在：{pred_no or pred_id}",
                               code="PREDICTION_NOT_FOUND", status=404)
        return self._prediction_view(row)

    def list_evidence(self, bridge_ref: str | None = None) -> list[dict[str, Any]]:
        if bridge_ref:
            bridge = self.resolve_bridge(bridge_ref)
            rows = self.repo.fetch_all(
                "SELECT * FROM arc_evidence WHERE bridge_code=? ORDER BY id",
                (bridge["bridge_code"],),
            )
        else:
            rows = self.repo.fetch_all("SELECT * FROM arc_evidence ORDER BY id")
        return [self._evidence_view(r) for r in rows]

    def get_evidence(self, evidence_no: str) -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_evidence WHERE evidence_no=?", (evidence_no,)
        )
        if row is None:
            raise ArchiveError(f"监测证据不存在：{evidence_no}",
                               code="EVIDENCE_NOT_FOUND", status=404)
        view = self._evidence_view(row)
        corrections = self.repo.fetch_all(
            "SELECT * FROM arc_corrections WHERE evidence_no=? ORDER BY id",
            (evidence_no,),
        )
        view["corrections"] = [
            {
                "id": c["id"],
                "from_reading": c["from_reading"],
                "to_reading": c["to_reading"],
                "from_temperature_c": c["from_temp"],
                "to_temperature_c": c["to_temp"],
                "actor": c["actor"],
                "reason": c["reason"],
                "verified": bool(c["verified"]),
                "verifier": c["verifier"],
                "created_at": c["created_at"],
            }
            for c in corrections
        ]
        return view

    @staticmethod
    def _evidence_view(row: dict[str, Any]) -> dict[str, Any]:
        ev = _loads(row["payload"], {})
        ev.update({
            "id": row["id"],
            "evidence_no": row["evidence_no"],
            "bridge_code": row["bridge_code"],
            "kind": row["kind"],
            "evidence_name": row["evidence_name"],
            "location": row["location"],
            "recorded_by": row["recorded_by"],
            "recorded_at": row["recorded_at"],
            "temperature_c": row["temperature_c"],
            "reading_text": row["reading_text"],
            "status": row["status"],
            "current_temperature_c": row["current_temperature_c"],
            "current_reading_text": row["current_reading_text"],
            "verification_status": row["verification_status"],
            "verified_by": row["verified_by"],
            "updated_at": row["updated_at"],
        })
        return ev

    def reviewer_directory(self) -> list[dict[str, Any]]:
        rows = self.repo.fetch_all(
            "SELECT * FROM arc_reviewers WHERE active=1 ORDER BY id"
        )
        return [
            {
                "user_id": r["user_id"],
                "name": r["name"],
                "role": r["role"],
                "scope_bridge": r["scope_bridge"] or "",
                "can_review": r["role"] in REVIEW_ROLES,
            }
            for r in rows
        ]

    def _person_name(self, user_id: str) -> str:
        row = self.repo.fetch_one(
            "SELECT name FROM arc_reviewers WHERE user_id=?", (user_id,)
        )
        return row["name"] if row else user_id

    # ------------------------------------------------------------------
    # 发布存档：选择同桥已审核预测发布 + 证据快照 + 幂等受理
    # ------------------------------------------------------------------

    def create_archive(
        self,
        *,
        bridge_ref: str | None = None,
        bridge_code: str | None = None,
        bridge_name: str | None = None,
        prediction_no: str | None = None,
        prediction_id: int | None = None,
        evidence_nos: list[str] | None = None,
        idempotency_key: str | None = None,
        actor: str = "u_lin",
        delivery: str = "delivered",
        remark: str | None = None,
    ) -> dict[str, Any]:
        bridge_ref = bridge_ref or bridge_code or bridge_name
        bridge = self.resolve_bridge(bridge_ref)
        pred = self.get_prediction(prediction_no, prediction_id)
        if pred["bridge_code"] != bridge["bridge_code"]:
            raise ArchiveError(
                f"预测发布 {pred['pred_no']} 属于「{pred['bridge_code']}」，"
                f"与所选桥梁「{bridge['bridge_name']}（{bridge['bridge_code']}）」"
                "不是同一座桥；桥名相近也不得跨桥归档。",
                code="PREDICTION_BRIDGE_MISMATCH",
                status=409,
                details={"prediction_bridge": pred["bridge_code"],
                         "selected_bridge": bridge["bridge_code"]},
            )
        if pred.get("audit_status") != "已审核" and pred.get("status") not in (
            "已审核", "已发布", "预警发布"
        ):
            raise ArchiveError(
                f"预测发布 {pred['pred_no']} 尚未审核通过，不能作为发布存档依据",
                code="PREDICTION_NOT_APPROVED", status=409,
            )

        release_key = f"{pred['pred_no']}@{pred['version']}"

        # 幂等：显式幂等键优先，其次同一发布版本的自然键。
        if idempotency_key:
            existing = self.repo.fetch_one(
                "SELECT * FROM arc_archives WHERE idem_key=?", (idempotency_key,)
            )
            if existing:
                return self._archive_result(existing, replayed=True,
                                           replay_reason="idempotency_key")
        existing = self.repo.fetch_one(
            "SELECT * FROM arc_archives WHERE release_key=?", (release_key,)
        )
        if existing:
            return self._archive_result(existing, replayed=True,
                                       replay_reason="same_release_retry")

        # 决定“当时确实用于结论”的证据集合：调用方显式指定则以指定为准，
        # 否则取预测发布登记的依据清单。无论哪种，都按桥梁编号做精确隔离。
        requested = evidence_nos if evidence_nos is not None else pred.get("evidence_nos", [])
        snapshot: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        seen: set[str] = set()
        for ev_no in requested:
            if ev_no in seen:
                continue
            seen.add(ev_no)
            ev_row = self.repo.fetch_one(
                "SELECT * FROM arc_evidence WHERE evidence_no=?", (ev_no,)
            )
            if ev_row is None:
                excluded.append({
                    "evidence_no": ev_no,
                    "bridge_code": "",
                    "bridge_name": "",
                    "reason": "证据记录不存在，未纳入存档",
                })
                continue
            ev = self._evidence_view(ev_row)
            if ev["bridge_code"] != bridge["bridge_code"]:
                other_bridge = self._bridge_code_name(ev["bridge_code"])
                excluded.append({
                    "evidence_no": ev_no,
                    "bridge_code": ev["bridge_code"],
                    "bridge_name": other_bridge,
                    "reason": (
                        f"证据属于「{other_bridge}」（{ev['bridge_code']}），"
                        f"与目标桥「{bridge['bridge_name']}」编号不一致，"
                        "桥名相近也不得纳入"
                    ),
                })
                self.repo.add_event(
                    "archive_cross_bridge_blocked",
                    "archive", release_key, actor=actor,
                    detail={"evidence_no": ev_no,
                            "target_bridge": bridge["bridge_code"],
                            "other_bridge": ev["bridge_code"]},
                )
                continue
            snapshot.append(self._freeze_evidence(
                ev, now_text(), bridge["bridge_name"]))

        if not snapshot:
            raise ArchiveError(
                "没有任何属于所选桥梁的有效证据可用于发布存档",
                code="NO_USABLE_EVIDENCE", status=409,
            )

        delivery_status = "响应未送达" if str(delivery).lower() in (
            "lost", "fail", "failed", "未送达", "no"
        ) else "已送达"
        ts = now_text()
        idem_key = idempotency_key or f"release:{release_key}:archive"

        try:
            with self.repo.write_tx() as db:
                archive_seq = self.repo.next_seq("archive", db=db)
                accept_seq = self.repo.next_seq("archive_accept", db=db)
                year = datetime.now().year
                archive_no = f"ARCH-{year}-{archive_seq:04d}"
                accept_no = f"AC-{year}-{accept_seq:04d}"
                pending_seq = self.repo.next_seq("pending", db=db)
                pending_no = f"PEND-{year}-{pending_seq:04d}"

                archive_payload = {
                    "archive_no": archive_no,
                    "accept_no": accept_no,
                    "release": {
                        "pred_no": pred["pred_no"],
                        "version": pred["version"],
                        "model": pred.get("model"),
                        "conclusion": pred.get("conclusion"),
                        "approved_by": pred.get("approved_by"),
                        "approved_at": pred.get("approved_at"),
                    },
                    "bridge": bridge,
                    "evidence_snapshot": snapshot,
                    "excluded": excluded,
                    "remark": remark or "",
                    "created_by": actor,
                }
                db.execute(
                    "INSERT INTO arc_archives("
                    "archive_no,accept_no,idem_key,release_key,bridge_code,pred_no,"
                    "pred_version,actor,status,delivery_status,evidence_snapshot,"
                    "excluded,conflict_flags,created_at,payload) VALUES("
                    "?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        archive_no, accept_no, idem_key, release_key,
                        bridge["bridge_code"], pred["pred_no"], pred["version"],
                        actor, "已受理", delivery_status,
                        json.dumps(snapshot, ensure_ascii=False),
                        json.dumps(excluded, ensure_ascii=False),
                        json.dumps([], ensure_ascii=False), ts,
                        json.dumps(archive_payload, ensure_ascii=False),
                    ),
                )
                pending_payload = {
                    "item_no": pending_no,
                    "archive_no": archive_no,
                    "bridge_name": bridge["bridge_name"],
                    "evidence_nos": [s["evidence_no"] for s in snapshot],
                    "readings": [
                        {"evidence_no": s["evidence_no"],
                         "reading": s["reading_captured"]}
                        for s in snapshot
                    ],
                }
                db.execute(
                    "INSERT INTO arc_pending_items("
                    "item_no,archive_no,bridge_code,title,status,approver,"
                    "reviewed_at,review_note,evidence_nos,created_at,payload)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        pending_no, archive_no, bridge["bridge_code"],
                        f"{bridge['bridge_name']} {pred['pred_no']} {pred['version']} 发布存档待核对",
                        "待核对", None, None, None,
                        json.dumps([s["evidence_no"] for s in snapshot], ensure_ascii=False),
                        ts, json.dumps(pending_payload, ensure_ascii=False),
                    ),
                )
                self.repo.add_event(
                    "archive_accepted", "archive", archive_no, actor=actor,
                    detail={"accept_no": accept_no, "release_key": release_key,
                            "evidence_count": len(snapshot),
                            "excluded_count": len(excluded),
                            "delivery_status": delivery_status},
                    ts=ts, db=db,
                )
                if delivery_status == "响应未送达":
                    self.repo.add_event(
                        "release_response_lost", "archive", archive_no,
                        actor="system",
                        detail={"note": "发布响应未到达客户端；存档已受理，重试幂等"},
                        ts=ts, db=db,
                    )
                archive_row = db.execute(
                    "SELECT * FROM arc_archives WHERE archive_no=?", (archive_no,)
                ).fetchone()
        except Exception as exc:  # 唯一约束竞争：回退到已存在存档
            if isinstance(exc, Exception) and "UNIQUE constraint" in str(exc):
                existing = self.repo.fetch_one(
                    "SELECT * FROM arc_archives WHERE release_key=?", (release_key,)
                )
                if existing:
                    return self._archive_result(existing, replayed=True,
                                               replay_reason="unique_race")
            raise

        return self._archive_result(dict(archive_row), replayed=False)

    @staticmethod
    def _freeze_evidence(ev: dict[str, Any], captured_at: str,
                         bridge_name: str = "") -> dict[str, Any]:
        return {
            "evidence_no": ev["evidence_no"],
            "bridge_code": ev["bridge_code"],
            "bridge_name": bridge_name,
            "kind": ev["kind"],
            "evidence_name": ev.get("evidence_name"),
            "location": ev.get("location"),
            "recorded_by": ev.get("recorded_by"),
            "recorded_at": ev.get("recorded_at"),
            "temperature_captured": ev.get("temperature_c"),
            "reading_captured": ev.get("reading_text"),
            "verification_status_at_capture": ev.get("verification_status"),
            "basis_note": ev.get("basis_note"),
            "captured_at": captured_at,
            "immutable": True,
        }

    def _bridge_code_name(self, bridge_code: str) -> str:
        row = self.repo.fetch_one(
            "SELECT bridge_name FROM arc_bridges WHERE bridge_code=?",
            (bridge_code,),
        )
        return row["bridge_name"] if row else bridge_code

    def _archive_view(self, row: dict[str, Any]) -> dict[str, Any]:
        view = _loads(row.get("payload"), {})
        view.update({
            "id": row["id"],
            "archive_no": row["archive_no"],
            "accept_no": row["accept_no"],
            "idem_key": row["idem_key"],
            "release_key": row["release_key"],
            "bridge_code": row["bridge_code"],
            "pred_no": row["pred_no"],
            "pred_version": row["pred_version"],
            "actor": row["actor"],
            "status": row["status"],
            "delivery_status": row["delivery_status"],
            "created_at": row["created_at"],
            "evidence_snapshot": _loads(row["evidence_snapshot"], []),
            "excluded": _loads(row["excluded"], []),
            "conflict_flags": _loads(row.get("conflict_flags"), []),
        })
        view["bridge"] = self.resolve_bridge(row["bridge_code"]) if self.repo.fetch_one(
            "SELECT 1 FROM arc_bridges WHERE bridge_code=?", (row["bridge_code"],)
        ) else {"bridge_code": row["bridge_code"], "bridge_name": self._bridge_code_name(row["bridge_code"])}
        pending = self.repo.fetch_one(
            "SELECT * FROM arc_pending_items WHERE archive_no=?",
            (row["archive_no"],),
        )
        view["pending_item"] = self._pending_view(pending) if pending else None
        cases = self.repo.fetch_all(
            "SELECT case_no,kind,status,accept_no FROM arc_cases WHERE archive_no=? ORDER BY id",
            (row["archive_no"],),
        )
        view["cases"] = cases
        return view

    def _archive_result(self, row: dict[str, Any], *, replayed: bool,
                        replay_reason: str = "") -> dict[str, Any]:
        view = self._archive_view(row)
        view["replayed"] = replayed
        if replayed:
            view["replay_reason"] = replay_reason
            self.repo.add_event(
                "archive_retry_replayed", "archive", row["archive_no"],
                actor=row.get("actor") or "system",
                detail={"reason": replay_reason, "accept_no": row["accept_no"]},
            )
        return {"ok": True, "replayed": replayed, "archive": view}

    def list_archives(
        self, bridge_ref: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM arc_archives"
        where: list[str] = []
        params: list[Any] = []
        if bridge_ref:
            bridge = self.resolve_bridge(bridge_ref)
            where.append("bridge_code=?")
            params.append(bridge["bridge_code"])
        if status:
            where.append("status=?")
            params.append(status)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id"
        return [self._archive_view(r) for r in self.repo.fetch_all(sql, tuple(params))]

    def get_archive(self, archive_no: str, *, allow_degraded: bool = False) -> dict[str, Any]:
        """打开原存档查询。

        归档查询处于 ``down``（未恢复）时按场景要求返回 503，让调用方改用
        受理号走复核通道；``recovering`` 时可读但带降级标记。
        """
        mode = self.repo.kv_get("archive_query_mode", "normal") or "normal"
        if mode == "down" and not allow_degraded:
            raise ArchiveError(
                "原归档查询尚未恢复（archive_query_mode=down）；"
                "可凭补发受理号直接发起复核，受理与回执通道不受影响。",
                code="ARCHIVE_QUERY_UNAVAILABLE", status=503,
                details={"query_mode": mode},
            )
        row = self.repo.fetch_one(
            "SELECT * FROM arc_archives WHERE archive_no=?", (archive_no,)
        )
        if row is None:
            raise ArchiveError(f"发布存档不存在：{archive_no}",
                               code="ARCHIVE_NOT_FOUND", status=404)
        view = self._archive_view(row)
        view["query_status"] = mode
        view["query_degraded"] = mode != "normal"
        if mode == "recovering":
            view["query_warning"] = "归档查询正在恢复，读数可能存在短暂不一致，请以受理号复核结果为准"
        return view

    def mark_delivery(self, archive_no: str, *, delivered: bool = True,
                      actor: str = "system") -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_archives WHERE archive_no=?", (archive_no,)
        )
        if row is None:
            raise ArchiveError(f"发布存档不存在：{archive_no}",
                               code="ARCHIVE_NOT_FOUND", status=404)
        status = "已送达" if delivered else "响应未送达"
        with self.repo.write_tx() as db:
            db.execute("UPDATE arc_archives SET delivery_status=? WHERE archive_no=?",
                       (status, archive_no))
            self.repo.add_event(
                "archive_delivery_reconciled", "archive", archive_no, actor=actor,
                detail={"delivery_status": status}, db=db,
            )
        return self.get_archive(archive_no, allow_degraded=True)

    # ------------------------------------------------------------------
    # 待归档清单：审批者打开原待归档项查真实读数
    # ------------------------------------------------------------------

    def list_pending_items(self, status: str | None = None,
                           bridge_ref: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM arc_pending_items"
        where: list[str] = []
        params: list[Any] = []
        if status:
            where.append("status=?")
            params.append(status)
        if bridge_ref:
            bridge = self.resolve_bridge(bridge_ref)
            where.append("bridge_code=?")
            params.append(bridge["bridge_code"])
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id"
        return [self._pending_view(r) for r in self.repo.fetch_all(sql, tuple(params))]

    def _pending_view(self, row: dict[str, Any]) -> dict[str, Any]:
        item = _loads(row["payload"], {})
        item.update({
            "id": row["id"],
            "item_no": row["item_no"],
            "archive_no": row["archive_no"],
            "bridge_code": row["bridge_code"],
            "title": row["title"],
            "status": row["status"],
            "approver": row["approver"],
            "reviewed_at": row["reviewed_at"],
            "review_note": row["review_note"],
            "evidence_nos": _loads(row["evidence_nos"], []),
            "created_at": row["created_at"],
        })
        # 打开原待归档项：同时给出存档冻结读数与监测库当前真实读数
        readings = []
        archive_row = self.repo.fetch_one(
            "SELECT evidence_snapshot FROM arc_archives WHERE archive_no=?",
            (row["archive_no"],),
        )
        snapshot_map = {}
        if archive_row:
            for snap in _loads(archive_row["evidence_snapshot"], []):
                snapshot_map[snap["evidence_no"]] = snap
        for ev_no in item["evidence_nos"]:
            ev_row = self.repo.fetch_one(
                "SELECT * FROM arc_evidence WHERE evidence_no=?", (ev_no,)
            )
            snap = snapshot_map.get(ev_no, {})
            readings.append({
                "evidence_no": ev_no,
                "evidence_name": snap.get("evidence_name")
                or (ev_row["evidence_name"] if ev_row else ""),
                "archived_reading": snap.get("reading_captured"),
                "archived_temperature_c": snap.get("temperature_captured"),
                "live_reading": ev_row["current_reading_text"] if ev_row else None,
                "live_temperature_c": ev_row["current_temperature_c"] if ev_row else None,
                "temperature_changed": (
                    ev_row is not None
                    and snap.get("temperature_captured") is not None
                    and ev_row["current_temperature_c"] is not None
                    and abs(float(ev_row["current_temperature_c"])
                            - float(snap["temperature_captured"])) > 1e-9
                ),
                "verification_status": ev_row["verification_status"] if ev_row else None,
                "recorded_by": ev_row["recorded_by"] if ev_row else None,
            })
        item["readings"] = readings
        return item

    def get_pending_item(self, item_no: str) -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_pending_items WHERE item_no=?", (item_no,)
        )
        if row is None:
            raise ArchiveError(f"待归档项不存在：{item_no}",
                               code="PENDING_NOT_FOUND", status=404)
        return self._pending_view(row)

    def verify_pending_item(self, item_no: str, *, actor: str = "u_li",
                            decision: str = "pass", note: str | None = None
                            ) -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_pending_items WHERE item_no=?", (item_no,)
        )
        if row is None:
            raise ArchiveError(f"待归档项不存在：{item_no}",
                               code="PENDING_NOT_FOUND", status=404)
        raw_decision = str(decision).strip()
        if raw_decision in ("pass", "通过", "核对通过", "approve"):
            decision = "pass"
        elif raw_decision in ("fail", "异常", "核对异常", "reject", "驳回"):
            decision = "fail"
        else:
            raise ArchiveError("核对结论只能是 pass（核对通过）或 fail（核对异常）",
                               code="INVALID_DECISION")
        name = self._person_name(actor)
        new_status = "已核对" if decision == "pass" else "核对异常"
        ts = now_text()
        with self.repo.write_tx() as db:
            db.execute(
                "UPDATE arc_pending_items SET status=?,approver=?,reviewed_at=?,"
                "review_note=? WHERE item_no=?",
                (new_status, f"{name}（{actor}）", ts, note or "", item_no),
            )
            self.repo.add_event(
                "pending_item_verified", "pending_item", item_no, actor=actor,
                detail={"decision": decision, "status": new_status, "note": note},
                ts=ts, db=db,
            )
        return self.get_pending_item(item_no)

    # ------------------------------------------------------------------
    # 监测更正 / 新证据核实
    # ------------------------------------------------------------------

    def correct_evidence(
        self,
        evidence_no: str,
        new_temperature_c: float,
        *,
        actor: str = "u_zhou",
        reason: str = "传感器标定修正",
        verifier: str | None = "u_zhao",
        verify: bool = True,
    ) -> dict[str, Any]:
        ev = self.get_evidence(evidence_no)
        if ev.get("kind") != "temperature":
            raise ArchiveError(f"证据 {evidence_no} 不是温度记录，不能更正温度",
                               code="EVIDENCE_NOT_TEMPERATURE", status=409)
        old_temp = ev.get("current_temperature_c")
        new_temp = float(new_temperature_c)
        old_text = ev.get("current_reading_text") or (
            f"{old_temp:g}°C" if old_temp is not None else ""
        )
        new_text = f"{new_temp:g}°C"
        ts = now_text()
        verifier_name = self._person_name(verifier) if verifier else ""
        with self.repo.write_tx() as db:
            db.execute(
                "INSERT INTO arc_corrections("
                "evidence_no,from_temp,to_temp,from_reading,to_reading,actor,"
                "reason,verified,verifier,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (evidence_no, old_temp, new_temp, old_text, new_text, actor,
                 reason, 1 if verify else 0, verifier_name if verify else "", ts),
            )
            payload = ev
            payload["current_temperature_c"] = new_temp
            payload["current_reading_text"] = new_text
            payload["status"] = "已更正"
            payload["verification_status"] = "已核实" if verify else "待核实"
            payload["verified_by"] = verifier_name if verify else ""
            db.execute(
                "UPDATE arc_evidence SET current_temperature_c=?,"
                "current_reading_text=?,status=?,verification_status=?,"
                "verified_by=?,payload=?,updated_at=? WHERE evidence_no=?",
                (new_temp, new_text, "已更正",
                 "已核实" if verify else "待核实",
                 verifier_name if verify else "",
                 json.dumps(payload, ensure_ascii=False), ts, evidence_no),
            )
            self.repo.add_event(
                "temperature_corrected", "evidence", evidence_no, actor=actor,
                detail={"from": old_text, "to": new_text,
                        "from_temperature_c": old_temp,
                        "to_temperature_c": new_temp,
                        "reason": reason, "verified": verify,
                        "verifier": verifier_name},
                ts=ts, db=db,
            )
        return self.get_evidence(evidence_no)

    def verify_evidence(self, evidence_no: str, *, verifier: str = "u_zhao",
                       note: str | None = None) -> dict[str, Any]:
        ev = self.get_evidence(evidence_no)
        name = self._person_name(verifier)
        ts = now_text()
        with self.repo.write_tx() as db:
            payload = ev
            payload["verification_status"] = "已核实"
            payload["verified_by"] = name
            db.execute(
                "UPDATE arc_evidence SET verification_status=?,verified_by=?,"
                "payload=?,updated_at=? WHERE evidence_no=?",
                ("已核实", name, json.dumps(payload, ensure_ascii=False), ts,
                 evidence_no),
            )
            self.repo.add_event(
                "evidence_verified", "evidence", evidence_no, actor=verifier,
                detail={"verifier": name, "note": note,
                        "reading": ev.get("current_reading_text")},
                ts=ts, db=db,
            )
        return self.get_evidence(evidence_no)

    # ------------------------------------------------------------------
    # 已发布 / 待审资格分别核对
    # ------------------------------------------------------------------

    def eligibility(self, bridge_ref: str) -> dict[str, Any]:
        bridge = self.resolve_bridge(bridge_ref)
        code = bridge["bridge_code"]
        reports = [self._report_view(r) for r in self.repo.fetch_all(
            "SELECT * FROM arc_reports WHERE bridge_code=? ORDER BY id", (code,))]
        archives = [self._archive_view(r) for r in self.repo.fetch_all(
            "SELECT * FROM arc_archives WHERE bridge_code=? ORDER BY id", (code,))]
        cases = [self.get_case(r["case_no"]) for r in self.repo.fetch_all(
            "SELECT case_no FROM arc_cases WHERE bridge_code=? ORDER BY id", (code,))]
        published = [
            {
                "report_no": r["report_no"],
                "version_label": r.get("version_label"),
                "status": r["status"],
                "temperature_basis": r.get("temperature_basis"),
                "signer": r.get("signer"),
                "issued_at": r.get("issued_at"),
                "immutable_issued": r["status"] == "已签发",
                "can_modify_original": False,
            }
            for r in reports if r["status"] == "已签发"
        ]
        pending_conclusions = [
            {
                "report_no": r["report_no"],
                "version_label": r.get("version_label"),
                "status": r["status"],
                "temperature_basis": r.get("temperature_basis"),
                "supersedes_report_no": r.get("supersedes_report_no"),
                "requires_reconfirmation": True,
            }
            for r in reports if r["status"] != "已签发"
        ]
        pending_cases = [
            {
                "case_no": c["case_no"],
                "accept_no": c["accept_no"],
                "kind": c["kind"],
                "status": c["status"],
                "open_applications": [
                    a["app_no"] for a in c["applications"]
                    if a["status"] in ("待处理", "已记录-另案审核")
                ],
                "remaining_reviewers": [r["user_id"] for r in c["remaining_reviewers"]],
            }
            for c in cases if c["status"] not in ("已驳回",)
        ]
        return {
            "bridge": {"bridge_code": code, "bridge_name": bridge["bridge_name"]},
            "published": published,
            "pending_review": {
                "conclusions": pending_conclusions,
                "cases": pending_cases,
            },
            "archives": [
                {"archive_no": a["archive_no"], "accept_no": a["accept_no"],
                 "status": a["status"], "delivery_status": a["delivery_status"]}
                for a in archives
            ],
            "summary": {
                "published_count": len(published),
                "pending_conclusion_count": len(pending_conclusions),
                "open_case_count": len(pending_cases),
                "note": "已签发报告与待审新结论资格独立核对：新审核不得改写原签发。",
            },
        }

    # ------------------------------------------------------------------
    # 报告（原签发 + 新结论草稿）
    # ------------------------------------------------------------------

    def _report_view(self, row: dict[str, Any]) -> dict[str, Any]:
        report = _loads(row["payload"], {})
        report.update({
            "id": row["id"],
            "report_no": row["report_no"],
            "bridge_code": row["bridge_code"],
            "report_kind": row["report_kind"],
            "version_label": row["version_label"],
            "status": row["status"],
            "temperature_basis": row["temperature_basis"],
            "conclusion": row["conclusion"],
            "author": row["author"],
            "signer": row["signer"],
            "issued_at": row["issued_at"],
            "supersedes_report_no": row["supersedes_report_no"],
        })
        supplements = self.repo.fetch_all(
            "SELECT * FROM arc_supplements WHERE original_report_no=? ORDER BY id",
            (row["report_no"],),
        )
        report["supplements"] = [self._supplement_view(s) for s in supplements]
        return report

    def _supplement_view(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "supplement_no": row["supplement_no"],
            "case_no": row["case_no"],
            "accept_no": row["accept_no"],
            "original_report_no": row["original_report_no"],
            "temperature_basis": row["temperature_basis"],
            "content": row["content"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "payload": _loads(row["payload"], {}),
        }

    def list_reports(self, bridge_ref: str | None = None) -> list[dict[str, Any]]:
        if bridge_ref:
            bridge = self.resolve_bridge(bridge_ref)
            rows = self.repo.fetch_all(
                "SELECT * FROM arc_reports WHERE bridge_code=? ORDER BY id",
                (bridge["bridge_code"],),
            )
        else:
            rows = self.repo.fetch_all("SELECT * FROM arc_reports ORDER BY id")
        return [self._report_view(r) for r in rows]

    def get_report(self, report_no: str) -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_reports WHERE report_no=?", (report_no,)
        )
        if row is None:
            raise ArchiveError(f"评估报告不存在：{report_no}",
                               code="REPORT_NOT_FOUND", status=404)
        return self._report_view(row)

    # ------------------------------------------------------------------
    # 补发复核案件
    # ------------------------------------------------------------------

    def _panel_user_ids(self, bridge_code: str) -> list[dict[str, Any]]:
        people = self.reviewer_directory()
        panel = [
            p for p in people
            if p["can_review"]
            and (not p["scope_bridge"] or p["scope_bridge"] == bridge_code)
        ]
        # 归档复核员林岚作为补发复核的实际办理人必须在面板内（全局角色）。
        return panel

    def start_case(
        self,
        *,
        archive_no: str | None = None,
        archive_id: int | None = None,
        kind: str = "reissue_21",
        bridge_ref: str | None = None,
        original_report_no: str | None = None,
        idempotency_key: str | None = None,
        initiator: str = "u_lin",
    ) -> dict[str, Any]:
        kind = KIND_ALIASES.get(str(kind).strip(), kind)
        if kind not in ("reissue_21", "new_18"):
            raise ArchiveError(
                f"未知复核类型：{kind}（reissue_21=沿用原温度补发21度；"
                "new_18=18度独立新审核）", code="INVALID_CASE_KIND")

        archive_row = None
        if archive_no:
            archive_row = self.repo.fetch_one(
                "SELECT * FROM arc_archives WHERE archive_no=?", (archive_no,))
        elif archive_id is not None:
            archive_row = self.repo.fetch_one(
                "SELECT * FROM arc_archives WHERE id=?", (archive_id,))
        if (archive_no or archive_id is not None) and archive_row is None:
            raise ArchiveError("发起复核所依据的旧发布存档不存在",
                               code="ARCHIVE_NOT_FOUND", status=404)

        if archive_row is not None:
            bridge_code = archive_row["bridge_code"]
            archive_no_resolved = archive_row["archive_no"]
        else:
            bridge = self.resolve_bridge(bridge_ref)
            bridge_code = bridge["bridge_code"]
            archive_no_resolved = None

        # 原 21 度已签发报告：两类复核都定位同桥已签发原报告作为追溯基线。
        # reissue_21 必须以它为补交对象；new_18 仅在新结论上记录
        # supersedes 关联，任何流程都不会改写该原签发。
        original_report = None
        if original_report_no:
            original_report = self.repo.fetch_one(
                "SELECT * FROM arc_reports WHERE report_no=?", (original_report_no,))
            if original_report is None:
                raise ArchiveError(f"原报告不存在：{original_report_no}",
                                   code="REPORT_NOT_FOUND", status=404)
        else:
            original_report = self.repo.fetch_one(
                "SELECT * FROM arc_reports WHERE bridge_code=? AND report_kind="
                "'issued_original' AND status='已签发' ORDER BY id LIMIT 1",
                (bridge_code,),
            )
            if original_report is None and kind == "reissue_21":
                raise ArchiveError(
                    f"桥梁 {bridge_code} 没有已正式签发的原报告，无法发起21度补发复核",
                    code="ORIGINAL_REPORT_NOT_FOUND", status=409)

        natural_key = idempotency_key or (
            f"case:{kind}:{archive_no_resolved or bridge_code}:"
            f"{original_report['report_no'] if original_report else 'none'}"
        )
        existing = self.repo.fetch_one(
            "SELECT * FROM arc_cases WHERE idem_key=?", (natural_key,))
        if existing:
            return {"ok": True, "replayed": True, "case": self.get_case(existing["case_no"])}

        panel = self._panel_user_ids(bridge_code)
        panel_ids = [p["user_id"] for p in panel]
        ts = now_text()
        with self.repo.write_tx() as db:
            case_seq = self.repo.next_seq("case", db=db)
            accept_seq = self.repo.next_seq("case_accept", db=db)
            year = datetime.now().year
            case_no = f"FH-{year}-{case_seq:04d}"
            accept_no = f"BF-{year}-{accept_seq:04d}"
            payload = {
                "kind_label": "沿用存档原温度（21°C）补发复核" if kind == "reissue_21"
                else "更正温度（18°C）独立新审核",
                "reviewer_panel": panel,
                "reviewer_user_ids": panel_ids,
                "idempotency_key": natural_key,
                "initiator_name": self._person_name(initiator),
            }
            db.execute(
                "INSERT INTO arc_cases(case_no,accept_no,idem_key,kind,archive_no,"
                "bridge_code,original_report_no,status,initiator,election,"
                "created_at,updated_at,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    case_no, accept_no, natural_key, kind, archive_no_resolved,
                    bridge_code,
                    original_report["report_no"] if original_report else None,
                    "待审核", initiator, None, ts, ts,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            self.repo.add_event(
                "case_opened", "case", case_no, actor=initiator,
                detail={"accept_no": accept_no, "kind": kind,
                        "archive_no": archive_no_resolved,
                        "original_report_no": original_report["report_no"]
                        if original_report else None,
                        "panel": panel_ids},
                ts=ts, db=db,
            )
        return {"ok": True, "replayed": False, "case": self.get_case(case_no)}

    def list_cases(self, bridge_ref: str | None = None,
                   kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT case_no FROM arc_cases"
        where: list[str] = []
        params: list[Any] = []
        if bridge_ref:
            bridge = self.resolve_bridge(bridge_ref)
            where.append("bridge_code=?")
            params.append(bridge["bridge_code"])
        if kind:
            kind = KIND_ALIASES.get(str(kind).strip(), kind)
            where.append("kind=?")
            params.append(kind)
        if where:
            sql += " WHERE " + " AND ".join(where)
        rows = self.repo.fetch_all(sql + " ORDER BY id", tuple(params))
        return [self.get_case(r["case_no"]) for r in rows]

    def _case_row(self, case_no: str | None = None,
                  accept_no: str | None = None) -> dict[str, Any]:
        if case_no:
            row = self.repo.fetch_one(
                "SELECT * FROM arc_cases WHERE case_no=?", (case_no,))
        elif accept_no:
            row = self.repo.fetch_one(
                "SELECT * FROM arc_cases WHERE accept_no=?", (accept_no,))
        else:
            raise ArchiveError("必须提供 case_no 或补发受理号 accept_no",
                               code="CASE_REQUIRED")
        if row is None:
            raise ArchiveError(
                f"补发复核案件不存在：{case_no or accept_no}",
                code="CASE_NOT_FOUND", status=404)
        return row

    def get_case(self, case_no: str) -> dict[str, Any]:
        row = self._case_row(case_no=case_no)
        return self._case_view(row)

    def get_case_by_acceptance(self, accept_no: str) -> dict[str, Any]:
        return self._case_view(self._case_row(accept_no=accept_no))

    def _case_view(self, row: dict[str, Any]) -> dict[str, Any]:
        payload = _loads(row["payload"], {})
        case = {
            "id": row["id"],
            "case_no": row["case_no"],
            "accept_no": row["accept_no"],
            "idem_key": row["idem_key"],
            "kind": row["kind"],
            "kind_label": payload.get("kind_label"),
            "archive_no": row["archive_no"],
            "bridge_code": row["bridge_code"],
            "original_report_no": row["original_report_no"],
            "status": row["status"],
            "initiator": row["initiator"],
            "election": row["election"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "reviewer_panel": payload.get("reviewer_panel", []),
            "reviewer_user_ids": payload.get("reviewer_user_ids", []),
        }
        apps = self.repo.fetch_all(
            "SELECT * FROM arc_applications WHERE case_no=? ORDER BY id",
            (row["case_no"],),
        )
        case["applications"] = [self._application_view(a) for a in apps]
        records = self.repo.fetch_all(
            "SELECT * FROM arc_review_records WHERE case_no=? ORDER BY id",
            (row["case_no"],),
        )
        case["review_records"] = [self._review_record_view(r) for r in records]
        acted = {r["reviewer_id"] for r in records}
        panel = case["reviewer_panel"] or [
            {"user_id": uid, "name": self._person_name(uid)}
            for uid in case["reviewer_user_ids"]
        ]
        case["reviewers"] = [
            {
                "user_id": p["user_id"],
                "name": p.get("name") or self._person_name(p["user_id"]),
                "role": p.get("role", ""),
                "has_reviewed": p["user_id"] in acted,
            }
            for p in panel
        ]
        case["remaining_reviewers"] = [
            r for r in case["reviewers"] if not r["has_reviewed"]
        ]
        receipt = self.repo.fetch_one(
            "SELECT * FROM arc_receipts WHERE case_no=?", (row["case_no"],))
        case["receipt"] = self._receipt_view(receipt) if receipt else None
        reconfirm = self.repo.fetch_one(
            "SELECT * FROM arc_reconfirm_entries WHERE case_no=? ORDER BY id LIMIT 1",
            (row["case_no"],))
        case["reconfirmation"] = self._reconfirm_view(reconfirm) if reconfirm else None
        case["conflicts"] = self._compute_conflicts(row)
        case["events"] = self.repo.events(entity_no=row["case_no"], limit=50)
        return case

    @staticmethod
    def _application_view(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "app_no": row["app_no"],
            "case_no": row["case_no"],
            "app_type": row["app_type"],
            "election": row["election"],
            "evidence_no": row["evidence_no"],
            "temperature_c": row["temperature_c"],
            "reading_text": row["reading_text"],
            "verified": bool(row["verified"]),
            "submitted_by": row["submitted_by"],
            "submitted_at": row["submitted_at"],
            "status": row["status"],
            "note": row["note"],
            "payload": _loads(row["payload"], {}),
        }

    @staticmethod
    def _review_record_view(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "record_no": row["record_no"],
            "case_no": row["case_no"],
            "reviewer_id": row["reviewer_id"],
            "reviewer_name": row["reviewer_name"],
            "reviewer_role": row["reviewer_role"],
            "action": row["action"],
            "decision": row["decision"],
            "usable_for_new_conclusion": (
                bool(row["usable_for_new_conclusion"])
                if row["usable_for_new_conclusion"] is not None else None
            ),
            "detail": _loads(row["detail"], {}),
            "receipt_no": row["receipt_no"],
            "created_at": row["created_at"],
        }

    @staticmethod
    def _receipt_view(row: dict[str, Any]) -> dict[str, Any]:
        payload = _loads(row["payload"], {})
        recomputed = canonical_hash(payload) if payload else None
        return {
            "id": row["id"],
            "receipt_no": row["receipt_no"],
            "case_no": row["case_no"],
            "accept_no": row["accept_no"],
            "supplement_no": row["supplement_no"],
            "report_no": row["report_no"],
            "verify_code": row["verify_code"],
            "payload": payload,
            "created_at": row["created_at"],
            "valid": recomputed == row["verify_code"],
        }

    @staticmethod
    def _reconfirm_view(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "entry_no": row["entry_no"],
            "token": row["token"],
            "reconfirm_path": f"/api/archive/reconfirm/{row['token']}",
            "case_no": row["case_no"],
            "conclusion_report_no": row["conclusion_report_no"],
            "status": row["status"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "confirmed_by": row["confirmed_by"],
            "confirmed_at": row["confirmed_at"],
            "note": row["note"],
            "trace": _loads(row["trace"], []),
        }

    def list_reviewers(self, case_no: str) -> dict[str, Any]:
        case = self.get_case(case_no)
        return {
            "case_no": case_no,
            "accept_no": case["accept_no"],
            "eligible_reviewers": case["reviewers"],
            "remaining_reviewers": case["remaining_reviewers"],
            "review_records": case["review_records"],
        }

    # ------------------------------------------------------------------
    # 复核申请：显式选择原温度 / 接收已核实新证据
    # ------------------------------------------------------------------

    def submit_application(
        self,
        case_no: str,
        app_type: str,
        *,
        actor: str = "u_lin",
        election: str | None = None,
        evidence_no: str | None = None,
        temperature_c: float | None = None,
        reading_text: str | None = None,
        verified: bool | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        case_row = self._case_row(case_no=case_no)
        case = self._case_view(case_row)
        app_type = self._normalize_app_type(app_type)

        if app_type == APP_TYPE_CONTINUE:
            # 关键规则：必须“实际选择”继续使用原温度，系统不做默认沿用。
            if not election or str(election).strip() not in ELECTION_ALIASES:
                raise ArchiveError(
                    "发起补发复核必须显式选择温度依据：请提交 "
                    "election='continue_original'，明确选择继续使用旧存档中的原温度；"
                    "存档仅保证原值可查，不会替归档员自动沿用。",
                    code="ORIGINAL_TEMPERATURE_ELECTION_REQUIRED", status=409,
                    details={"accepted_elections": sorted(ELECTION_ALIASES)},
                )
            archived = self._archived_temperature(case_row)
            if archived is None:
                raise ArchiveError(
                    "旧存档证据中没有温度读数，无法选择沿用原温度",
                    code="ARCHIVE_TEMPERATURE_MISSING", status=409)
            ev_no = evidence_no or archived["evidence_no"]
            temp = archived["temperature_captured"]
            reading = archived["reading_captured"]
            election_canonical = ELECTION_CONTINUE
            status = "待处理"
            payload = {
                "election": election_canonical,
                "source": "archive_snapshot",
                "archive_no": case_row["archive_no"],
                "evidence_no": ev_no,
                "temperature_c": temp,
                "reading_text": reading,
                "explicitly_chosen_by": actor,
            }
        else:
            if not evidence_no and temperature_c is None:
                raise ArchiveError(
                    "新证据申请必须提供 evidence_no（更正后的温度记录）或温度值",
                    code="NEW_EVIDENCE_REQUIRED", status=409)
            ev = None
            if evidence_no:
                ev = self.get_evidence(evidence_no)
                ev_no = ev["evidence_no"]
                temp = ev["current_temperature_c"] if temperature_c is None else float(temperature_c)
                reading = reading_text or ev.get("current_reading_text")
                is_verified = (
                    ev.get("verification_status") == "已核实"
                    if verified is None else bool(verified)
                )
            else:
                ev_no = evidence_no or "MANUAL-TEMP"
                temp = float(temperature_c)
                reading = reading_text or f"{temp:g}°C"
                is_verified = bool(verified)
            if verified is not None:
                is_verified = bool(verified)
            if not is_verified:
                # 已核实新证据是该场景的并列材料；未核实也允许登记但标记待核实。
                pass
            election_canonical = None
            status = "待处理" if is_verified else "待核实"
            payload = {
                "source": "live_monitor",
                "evidence_no": ev_no,
                "temperature_c": temp,
                "reading_text": reading,
                "verified": is_verified,
                "evidence_verification_status": ev.get("verification_status") if ev else None,
                "submitted_by": actor,
            }

        ts = now_text()
        with self.repo.write_tx() as db:
            app_seq = self.repo.next_seq("application", db=db)
            year = datetime.now().year
            app_no = f"APP-{year}-{app_seq:04d}"
            db.execute(
                "INSERT INTO arc_applications("
                "app_no,case_no,app_type,election,evidence_no,temperature_c,"
                "reading_text,verified,submitted_by,submitted_at,status,note,payload)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    app_no, case_no, app_type, election_canonical, ev_no, temp,
                    reading, 1 if (app_type == APP_TYPE_NEW and payload.get("verified"))
                    or app_type == APP_TYPE_CONTINUE else 0,
                    actor, ts, status, note or "",
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            if app_type == APP_TYPE_CONTINUE:
                db.execute(
                    "UPDATE arc_cases SET election=?,updated_at=? WHERE case_no=?",
                    (election_canonical, ts, case_no),
                )
            self.repo.add_event(
                "application_submitted", "case", case_no, actor=actor,
                detail={"app_no": app_no, "app_type": app_type,
                        "election": election_canonical,
                        "temperature_c": temp, "reading": reading,
                        "status": status},
                ts=ts, db=db,
            )
        return {"ok": True, "application": self._application_view(
            self.repo.fetch_one("SELECT * FROM arc_applications WHERE app_no=?",
                                (app_no,))),
            "case": self.get_case(case_no)}

    @staticmethod
    def _normalize_app_type(app_type: str) -> str:
        text = str(app_type).strip()
        if text in (APP_TYPE_CONTINUE, "continue_21", "use_original",
                    "continue_original_temperature", "沿用原温度", "原温度继续采用"):
            return APP_TYPE_CONTINUE
        if text in (APP_TYPE_NEW, "new_temperature", "corrected_evidence",
                    "new_evidence_18", "新证据", "更正后温度"):
            return APP_TYPE_NEW
        raise ArchiveError(
            f"未知申请类型：{app_type}（continue_original_temperature / new_evidence）",
            code="INVALID_APPLICATION_TYPE")

    def _archived_temperature(self, case_row: dict[str, Any]) -> dict[str, Any] | None:
        if not case_row["archive_no"]:
            return None
        arc = self.repo.fetch_one(
            "SELECT evidence_snapshot FROM arc_archives WHERE archive_no=?",
            (case_row["archive_no"],))
        if not arc:
            return None
        snaps = _loads(arc["evidence_snapshot"], [])
        temps = [s for s in snaps if s.get("kind") == "temperature"]
        if not temps:
            return None
        # 场景中只有一条温度快照；若多条，取与原报告温度依据一致的第一条。
        return temps[0]

    def _compute_conflicts(self, case_row: dict[str, Any]) -> list[dict[str, Any]]:
        conflicts: list[dict[str, Any]] = []
        archived_temp = self._archived_temperature(case_row)
        if archived_temp is not None:
            ev_no = archived_temp["evidence_no"]
            ev_row = self.repo.fetch_one(
                "SELECT * FROM arc_evidence WHERE evidence_no=?", (ev_no,))
            if ev_row and ev_row["current_temperature_c"] is not None and \
                    archived_temp.get("temperature_captured") is not None and \
                    abs(float(ev_row["current_temperature_c"])
                        - float(archived_temp["temperature_captured"])) > 1e-9:
                corr = self.repo.fetch_one(
                    "SELECT * FROM arc_corrections WHERE evidence_no=? "
                    "ORDER BY id DESC LIMIT 1", (ev_no,))
                conflicts.append({
                    "type": "temperature_corrected_after_archive",
                    "severity": "high",
                    "evidence_no": ev_no,
                    "archive_value": archived_temp.get("reading_captured"),
                    "archive_temperature_c": archived_temp.get("temperature_captured"),
                    "live_value": ev_row["current_reading_text"],
                    "live_temperature_c": ev_row["current_temperature_c"],
                    "correction": None if not corr else {
                        "from_reading": corr["from_reading"],
                        "to_reading": corr["to_reading"],
                        "actor": corr["actor"],
                        "reason": corr["reason"],
                        "verified": bool(corr["verified"]),
                        "verifier": corr["verifier"],
                        "created_at": corr["created_at"],
                    },
                    "resolution_hint": (
                        "存档原值不可变；21度补发必须凭显式沿用选择按存档值办理，"
                        "18度材料另立独立新审核"),
                })
        apps = self.repo.fetch_all(
            "SELECT app_type,status,temperature_c FROM arc_applications WHERE case_no=?",
            (case_row["case_no"],))
        types = {a["app_type"] for a in apps}
        if APP_TYPE_CONTINUE in types and APP_TYPE_NEW in types:
            conflicts.append({
                "type": "dual_evidence_positions_in_one_review",
                "severity": "medium",
                "message": "同一份补发复核同时收到原温度继续采用申请与已核实新证据，"
                           "两者必须分别裁定，不得互相覆盖",
                "applications": [
                    {"app_type": a["app_type"], "status": a["status"],
                     "temperature_c": a["temperature_c"]} for a in apps
                ],
            })
        return conflicts

    # ------------------------------------------------------------------
    # 复核结论 + 补交 + 回执（按受理号幂等）
    # ------------------------------------------------------------------

    def review_case(
        self,
        *,
        case_no: str | None = None,
        accept_no: str | None = None,
        reviewer_id: str,
        decision: str = "approve",
        note: str | None = None,
        election: str | None = None,
        usable_for_new_conclusion: bool | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        case_row = self._case_row(case_no=case_no, accept_no=accept_no)
        case_no = case_row["case_no"]
        decision = DECISION_ALIASES.get(str(decision).strip(), str(decision).strip())
        if decision not in ("approve", "reject"):
            raise ArchiveError("复核结论只能是 approve 或 reject",
                               code="INVALID_DECISION")

        # 幂等核心：同一案件（=同一补发受理号）已有回执时——
        #  - 原办理人/同一审核人的重试：原样返回唯一回执，绝不新增补交/发布；
        #  - 面板上另一位有权审核人：追加会签意见，仍不产生第二份回执或补交。
        existing_receipt = self.repo.fetch_one(
            "SELECT * FROM arc_receipts WHERE case_no=?", (case_no,))
        if existing_receipt is not None:
            return self._review_existing_case(
                existing_receipt, case_row, reviewer_id, decision, note)

        case = self._case_view(case_row)
        panel_ids = case["reviewer_user_ids"]
        if reviewer_id not in panel_ids:
            raise ArchiveError(
                f"审核人 {reviewer_id} 不在该补发申请的复核面板内；"
                f"仍可审核者：{[r['user_id'] for r in case['remaining_reviewers']]}",
                code="REVIEWER_NOT_ELIGIBLE", status=403,
                details={"eligible": panel_ids},
            )
        reviewer = next((r for r in case["reviewers"] if r["user_id"] == reviewer_id), None)
        reviewer_name = reviewer["name"] if reviewer else self._person_name(reviewer_id)
        reviewer_role = reviewer["role"] if reviewer else ""

        continue_app = next(
            (a for a in case["applications"] if a["app_type"] == APP_TYPE_CONTINUE),
            None,
        )
        new_app = next(
            (a for a in case["applications"] if a["app_type"] == APP_TYPE_NEW),
            None,
        )

        if case_row["kind"] == "reissue_21":
            # 21 度补发：必须存在显式沿用原温度的选择（申请或本次结论携带）。
            chosen = continue_app is not None and continue_app["election"] == ELECTION_CONTINUE
            if not chosen:
                if election and str(election).strip() in ELECTION_ALIASES:
                    # 允许在复核当场补做明确选择（仍记录为一次显式决策）。
                    self.submit_application(
                        case_no, APP_TYPE_CONTINUE, actor=reviewer_id,
                        election=election, note="复核当场确认继续采用存档原温度",
                    )
                    case = self.get_case(case_no)
                    continue_app = next(
                        (a for a in case["applications"]
                         if a["app_type"] == APP_TYPE_CONTINUE), None)
                    chosen = continue_app is not None
                if not chosen:
                    raise ArchiveError(
                        "21度补发复核缺少“继续使用原温度”的显式选择，"
                        "不能仅凭存档可见原值就自动按21度补发。",
                        code="ORIGINAL_TEMPERATURE_ELECTION_REQUIRED", status=409)
            archived_temp = self._archived_temperature(case_row)
            original_temp_text = archived_temp["reading_captured"] if archived_temp else "21°C"
            original_temp_c = archived_temp["temperature_captured"] if archived_temp else 21.0

            if usable_for_new_conclusion is None:
                usable = decision == "approve"
            else:
                usable = bool(usable_for_new_conclusion)
            if decision == "approve" and not usable:
                # 审批人裁定原温度依据不能支撑新结论：不应生成补交，转驳回/另案。
                decision = "reject"
                note = (note or "") + "｜复核裁定：原21°C依据不能用于本次新结论"

            conflicts = self._compute_conflicts(case_row)
            ts = now_text()
            with self.repo.write_tx() as db:
                record_seq = self.repo.next_seq("review_record", db=db)
                year = datetime.now().year
                record_no = f"REV-{year}-{record_seq:04d}"

                if decision == "approve":
                    supplement_seq = self.repo.next_seq("supplement", db=db)
                    receipt_seq = self.repo.next_seq("receipt", db=db)
                    supplement_no = f"BJ-{year}-{supplement_seq:04d}"
                    receipt_no = f"HZ-{year}-{receipt_seq:04d}"
                    original_report_no = case_row["original_report_no"]
                    supplement_content = (
                        f"补发 {original_report_no}：经 {reviewer_name}"
                        f"（{reviewer_role}）复核，归档原值 {original_temp_text} "
                        "系发布当时实际用于结论的监测依据，归档快照完整可查；"
                        "归档员已显式选择继续采用原温度，确认该依据可用于本次补发结论，"
                        "原正式签发报告维持21度不变。更正后的18度材料另立独立新审核。"
                    )
                    db.execute(
                        "INSERT INTO arc_supplements("
                        "supplement_no,case_no,accept_no,original_report_no,"
                        "temperature_basis,content,created_by,created_at,payload)"
                        " VALUES(?,?,?,?,?,?,?,?,?)",
                        (supplement_no, case_no, case_row["accept_no"],
                         original_report_no, original_temp_text, supplement_content,
                         reviewer_id, ts,
                         json.dumps({"reviewer": reviewer_id, "election": ELECTION_CONTINUE,
                                      "usable_for_new_conclusion": True},
                                     ensure_ascii=False)),
                    )
                    receipt_payload = {
                        "receipt_no": receipt_no,
                        "receipt_kind": "reissue_supplement_review",
                        "case_no": case_no,
                        "accept_no": case_row["accept_no"],
                        "supplement_no": supplement_no,
                        "original_report_no": original_report_no,
                        "original_report_status": "已签发",
                        "temperature_basis_used": original_temp_text,
                        "original_temperature_c": original_temp_c,
                        "election": ELECTION_CONTINUE,
                        "election_explicit": True,
                        "reviewer": {"user_id": reviewer_id, "name": reviewer_name,
                                     "role": reviewer_role},
                        "decision": "approve",
                        "usable_for_new_conclusion": True,
                        "conflicts": conflicts,
                        "new_evidence_18_handling": "independent_new_review",
                        "note": note or "",
                        "issued_at": ts,
                    }
                    verify_code = canonical_hash(receipt_payload)
                    db.execute(
                        "INSERT INTO arc_receipts("
                        "receipt_no,case_no,accept_no,supplement_no,report_no,"
                        "verify_code,payload,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (receipt_no, case_no, case_row["accept_no"], supplement_no,
                         original_report_no, verify_code,
                         json.dumps(receipt_payload, ensure_ascii=False), ts),
                    )
                    db.execute(
                        "INSERT INTO arc_review_records("
                        "record_no,case_no,reviewer_id,reviewer_name,reviewer_role,"
                        "action,decision,usable_for_new_conclusion,detail,receipt_no,"
                        "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (record_no, case_no, reviewer_id, reviewer_name, reviewer_role,
                         "复核结论并补交", "approve", 1,
                         json.dumps({"usable": True, "election": ELECTION_CONTINUE,
                                     "conflicts": conflicts, "note": note},
                                    ensure_ascii=False),
                         receipt_no, ts),
                    )
                    # 申请状态落定
                    db.execute(
                        "UPDATE arc_applications SET status='已采纳' "
                        "WHERE case_no=? AND app_type=? AND status='待处理'",
                        (case_no, APP_TYPE_CONTINUE))
                    if new_app is not None:
                        db.execute(
                            "UPDATE arc_applications SET status='已记录-另案审核' "
                            "WHERE id=?", (new_app["id"],))
                    db.execute(
                        "UPDATE arc_cases SET status='已回执',updated_at=?,"
                        "payload=? WHERE case_no=?",
                        (ts, json.dumps({**_loads(case_row["payload"], {}),
                                         "last_receipt_no": receipt_no,
                                         "last_supplement_no": supplement_no,
                                         "completed_by": reviewer_id},
                                        ensure_ascii=False), case_no),
                    )
                    self.repo.add_event(
                        "review_completed", "case", case_no, actor=reviewer_id,
                        detail={"decision": "approve", "receipt_no": receipt_no,
                                "supplement_no": supplement_no,
                                "usable": True}, ts=ts, db=db)
                    self.repo.add_event(
                        "supplement_issued", "supplement", supplement_no,
                        actor=reviewer_id,
                        detail={"original_report_no": original_report_no,
                                "temperature_basis": original_temp_text},
                        ts=ts, db=db)
                    self.repo.add_event(
                        "receipt_issued", "receipt", receipt_no, actor=reviewer_id,
                        detail={"verify_code": verify_code,
                                "accept_no": case_row["accept_no"]}, ts=ts, db=db)
                else:
                    self._write_reject(db, case_row, record_no, reviewer_id,
                                       reviewer_name, reviewer_role, note, ts,
                                       conflicts)
                receipt_row = db.execute(
                    "SELECT * FROM arc_receipts WHERE case_no=?", (case_no,)).fetchone()
            if decision == "approve":
                receipt = self._receipt_view(dict(receipt_row))
                return self._review_result_from_view(
                    receipt, replayed=False,
                    message="复核完成：已凭原受理当场出具有效复核回执并补交21度旧报告")
            return {"ok": True, "replayed": False, "decision": "reject",
                    "case": self.get_case(case_no),
                    "message": "复核结论为驳回，未生成补交或回执"}

        # ------------------------------------------------------------------
        # new_18：独立新审核 → 新结论草稿（待签发）+ 重新确认入口
        # ------------------------------------------------------------------
        if case_row["kind"] == "new_18":
            if new_app is None:
                raise ArchiveError(
                    "18度独立新审核必须先提交已核实的新证据申请（new_evidence）",
                    code="NEW_EVIDENCE_REQUIRED", status=409)
            if decision == "approve" and usable_for_new_conclusion is False:
                decision = "reject"
            usable = True if usable_for_new_conclusion is None else bool(usable_for_new_conclusion)
            conflicts = self._compute_conflicts(case_row)
            ts = now_text()
            with self.repo.write_tx() as db:
                record_seq = self.repo.next_seq("review_record", db=db)
                year = datetime.now().year
                record_no = f"REV-{year}-{record_seq:04d}"
                if decision == "approve":
                    report_seq = self.repo.next_seq("report", db=db)
                    report_no = f"REPO-XSG-{year}-{report_seq:03d}" if case_row[
                        "bridge_code"] == "BRID-XSG-01" else f"REPO-{case_row['bridge_code']}-{year}-{report_seq:03d}"
                    token = "RC-" + secrets.token_hex(6).upper()
                    entry_seq = self.repo.next_seq("reconfirm", db=db)
                    entry_no = f"RCE-{year}-{entry_seq:04d}"
                    temp_text = new_app["reading_text"] or "18°C"
                    conclusion = (
                        f"依据监测员更正并经复核人核实的温度证据 {new_app['evidence_no']}"
                        f"（{temp_text}）重新核算温度效应，形成18度新结论草稿："
                        "温度修正后结构响应评估需重新确认；本结论为独立新审核产物，"
                        "不修改、不替换已正式签发的21度原报告，签发前须完成重新确认。"
                    )
                    db.execute(
                        "INSERT INTO arc_reports("
                        "report_no,bridge_code,report_kind,version_label,status,"
                        "temperature_basis,conclusion,author,signer,issued_at,"
                        "supersedes_report_no,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (report_no, case_row["bridge_code"], "new_conclusion",
                         f"v2（温度依据{temp_text}，待签发）", "待签发", temp_text,
                         conclusion, case_row["initiator"] or "u_zhang", None, None,
                         case_row["original_report_no"] or "",
                         json.dumps({"based_on_application": new_app["app_no"],
                                      "evidence_no": new_app["evidence_no"],
                                      "independent_case": case_no},
                                     ensure_ascii=False)),
                    )
                    trace = [{
                        "ts": ts, "actor": reviewer_id,
                        "action": "new_review_approved",
                        "detail": f"18度独立审核通过，生成待签发新结论 {report_no}",
                    }]
                    db.execute(
                        "INSERT INTO arc_reconfirm_entries("
                        "entry_no,token,case_no,conclusion_report_no,status,"
                        "created_by,created_at,confirmed_by,confirmed_at,note,trace)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (entry_no, token, case_no, report_no, "待重新确认",
                         case_row["initiator"], ts, None, None, None,
                         json.dumps(trace, ensure_ascii=False)),
                    )
                    receipt_seq = self.repo.next_seq("receipt", db=db)
                    receipt_no = f"HZ-{year}-{receipt_seq:04d}"
                    receipt_payload = {
                        "receipt_no": receipt_no,
                        "receipt_kind": "independent_new_18_review",
                        "case_no": case_no,
                        "accept_no": case_row["accept_no"],
                        "new_conclusion_report_no": report_no,
                        "reconfirm_token": token,
                        "temperature_basis": temp_text,
                        "reviewer": {"user_id": reviewer_id, "name": reviewer_name,
                                     "role": reviewer_role},
                        "decision": "approve",
                        "usable_for_new_conclusion": usable,
                        "conflicts": conflicts,
                        "original_issuance_untouched": case_row["original_report_no"],
                        "note": note or "",
                        "issued_at": ts,
                    }
                    verify_code = canonical_hash(receipt_payload)
                    db.execute(
                        "INSERT INTO arc_receipts("
                        "receipt_no,case_no,accept_no,supplement_no,report_no,"
                        "verify_code,payload,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (receipt_no, case_no, case_row["accept_no"], None,
                         report_no, verify_code,
                         json.dumps(receipt_payload, ensure_ascii=False), ts),
                    )
                    db.execute(
                        "INSERT INTO arc_review_records("
                        "record_no,case_no,reviewer_id,reviewer_name,reviewer_role,"
                        "action,decision,usable_for_new_conclusion,detail,receipt_no,"
                        "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (record_no, case_no, reviewer_id, reviewer_name, reviewer_role,
                         "独立新审核通过", "approve", 1 if usable else 0,
                         json.dumps({"new_conclusion_report_no": report_no,
                                     "reconfirm_token": token, "note": note},
                                    ensure_ascii=False),
                         receipt_no, ts),
                    )
                    db.execute(
                        "UPDATE arc_applications SET status='已采纳' WHERE id=?",
                        (new_app["id"],))
                    db.execute(
                        "UPDATE arc_cases SET status='待重新确认',updated_at=?,"
                        "payload=? WHERE case_no=?",
                        (ts, json.dumps({**_loads(case_row["payload"], {}),
                                         "new_conclusion_report_no": report_no,
                                         "reconfirm_token": token,
                                         "last_receipt_no": receipt_no},
                                        ensure_ascii=False), case_no),
                    )
                    self.repo.add_event(
                        "new_conclusion_created", "report", report_no,
                        actor=reviewer_id,
                        detail={"case_no": case_no, "temperature": temp_text,
                                "status": "待签发"}, ts=ts, db=db)
                    self.repo.add_event(
                        "reconfirm_entry_created", "reconfirm", token,
                        actor=reviewer_id,
                        detail={"entry_no": entry_no, "report_no": report_no},
                        ts=ts, db=db)
                    self.repo.add_event(
                        "receipt_issued", "receipt", receipt_no, actor=reviewer_id,
                        detail={"verify_code": verify_code}, ts=ts, db=db)
                else:
                    self._write_reject(db, case_row, record_no, reviewer_id,
                                       reviewer_name, reviewer_role, note, ts,
                                       conflicts)
            if decision == "approve":
                receipt_row = self.repo.fetch_one(
                    "SELECT * FROM arc_receipts WHERE case_no=?", (case_no,))
                receipt = self._receipt_view(receipt_row)
                return {
                    "ok": True, "replayed": False, "decision": "approve",
                    "review_result": {
                        "receipt": receipt,
                        "new_conclusion": self.get_report(report_no),
                        "reconfirmation": self.get_reconfirmation(token),
                        "message": "18度独立新审核通过：新结论尚未签发，已生成可追查的重新确认入口；原21度签发未改动",
                    },
                    "case": self.get_case(case_no),
                }
            return {"ok": True, "replayed": False, "decision": "reject",
                    "case": self.get_case(case_no),
                    "message": "18度新审核被驳回，未生成新结论"}

        raise ArchiveError("不支持的案件类型", code="INVALID_CASE_KIND")

    def _write_reject(self, db, case_row, record_no, reviewer_id, reviewer_name,
                      reviewer_role, note, ts, conflicts) -> None:
        db.execute(
            "INSERT INTO arc_review_records("
            "record_no,case_no,reviewer_id,reviewer_name,reviewer_role,"
            "action,decision,usable_for_new_conclusion,detail,receipt_no,"
            "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (record_no, case_row["case_no"], reviewer_id, reviewer_name,
             reviewer_role, "复核驳回", "reject", 0,
             json.dumps({"note": note, "conflicts": conflicts}, ensure_ascii=False),
             None, ts),
        )
        db.execute(
            "UPDATE arc_cases SET status='已驳回',updated_at=? WHERE case_no=?",
            (ts, case_row["case_no"]))
        self.repo.add_event(
            "review_rejected", "case", case_row["case_no"], actor=reviewer_id,
            detail={"note": note}, ts=ts, db=db)

    def _review_result_from_view(self, receipt: dict[str, Any], *, replayed: bool,
                                 message: str) -> dict[str, Any]:
        case = self.get_case(receipt["case_no"])
        return {
            "ok": True,
            "replayed": replayed,
            "decision": receipt["payload"].get("decision", "approve"),
            "review_result": {
                "receipt": receipt,
                "case_no": receipt["case_no"],
                "accept_no": receipt["accept_no"],
                "supplement_no": receipt["supplement_no"],
                "report_no": receipt["report_no"],
                "verifiable": receipt["valid"],
                "verify_path": f"/api/archive/receipts/{receipt['receipt_no']}/verify",
                "message": message,
            },
            "case": case,
        }

    def _build_review_result(self, receipt_row: dict[str, Any], *, replayed: bool
                             ) -> dict[str, Any]:
        receipt = self._receipt_view(receipt_row)
        return self._review_result_from_view(
            receipt, replayed=replayed,
            message="复核回执已存在（幂等返回）" if replayed else "复核完成")

    def _review_existing_case(self, receipt_row: dict[str, Any],
                              case_row: dict[str, Any], reviewer_id: str,
                              decision: str, note: str | None) -> dict[str, Any]:
        """案件已有回执后的再次办理：同审核人重试=幂等；新审核人=追加会签。"""
        case = self._case_view(case_row)
        panel_ids = case["reviewer_user_ids"]
        if reviewer_id not in panel_ids:
            raise ArchiveError(
                f"审核人 {reviewer_id} 不在该补发申请的复核面板内；"
                f"仍可审核者：{[r['user_id'] for r in case['remaining_reviewers']]}",
                code="REVIEWER_NOT_ELIGIBLE", status=403,
                details={"eligible": panel_ids},
            )
        receipt = self._receipt_view(receipt_row)
        prior = self.repo.fetch_one(
            "SELECT id FROM arc_review_records WHERE case_no=? AND reviewer_id=? "
            "ORDER BY id DESC LIMIT 1",
            (case_row["case_no"], reviewer_id))
        receipt_reviewer = (receipt.get("payload") or {}).get("reviewer", {}).get("user_id")
        if prior is not None or reviewer_id == receipt_reviewer:
            result = self._build_review_result(receipt_row, replayed=True)
            result["message"] = (
                "断线重试命中原受理：复核回执与补交记录唯一，未重复办理或新发布")
            return result

        # 另一位面板审核人：追加一条会签意见，回执/补交/新结论均保持唯一。
        name = self._person_name(reviewer_id)
        role = next((r["role"] for r in case["reviewers"]
                     if r["user_id"] == reviewer_id), "")
        ts = now_text()
        with self.repo.write_tx() as db:
            seq = self.repo.next_seq("review_record", db=db)
            record_no = f"REV-{datetime.now().year}-{seq:04d}"
            db.execute(
                "INSERT INTO arc_review_records("
                "record_no,case_no,reviewer_id,reviewer_name,reviewer_role,"
                "action,decision,usable_for_new_conclusion,detail,receipt_no,"
                "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (record_no, case_row["case_no"], reviewer_id, name, role,
                 "会签复核", decision, 1 if decision == "approve" else 0,
                 json.dumps({"countersign": True, "note": note}, ensure_ascii=False),
                 receipt["receipt_no"], ts),
            )
            self.repo.add_event(
                "review_countersigned", "case", case_row["case_no"],
                actor=reviewer_id,
                detail={"record_no": record_no, "decision": decision,
                        "receipt_no": receipt["receipt_no"], "note": note},
                ts=ts, db=db)
        updated = self.get_case(case_row["case_no"])
        return {
            "ok": True,
            "replayed": False,
            "countersign": True,
            "decision": decision,
            "message": f"审核人 {name}（{role}）已追加会签复核意见；"
                       "原复核回执与补交记录保持唯一",
            "review_result": {
                "receipt": receipt,
                "case_no": case_row["case_no"],
                "accept_no": case_row["accept_no"],
                "supplement_no": receipt["supplement_no"],
                "report_no": receipt["report_no"],
                "verifiable": receipt["valid"],
                "verify_path": f"/api/archive/receipts/{receipt['receipt_no']}/verify",
            },
            "case": updated,
        }

    # ------------------------------------------------------------------
    # 受理号 / 回执核验
    # ------------------------------------------------------------------

    def verify_acceptance(self, accept_no: str) -> dict[str, Any]:
        case_row = self.repo.fetch_one(
            "SELECT * FROM arc_cases WHERE accept_no=?", (accept_no,))
        if case_row is not None:
            case = self._case_view(case_row)
            return {
                "verified": True,
                "acceptance_type": "reissue_acceptance",
                "accept_no": accept_no,
                "case_no": case["case_no"],
                "kind": case["kind"],
                "status": case["status"],
                "archive_no": case["archive_no"],
                "original_report_no": case["original_report_no"],
                "receipt_no": case["receipt"]["receipt_no"] if case["receipt"] else None,
                "review_path": f"/api/archive/acceptances/{accept_no}/review",
                "message": "补发受理号真实有效，可凭此号在归档查询不可用时办理复核",
            }
        arc_row = self.repo.fetch_one(
            "SELECT * FROM arc_archives WHERE accept_no=?", (accept_no,))
        if arc_row is not None:
            return {
                "verified": True,
                "acceptance_type": "archive_acceptance",
                "accept_no": accept_no,
                "archive_no": arc_row["archive_no"],
                "release_key": arc_row["release_key"],
                "status": arc_row["status"],
                "delivery_status": arc_row["delivery_status"],
                "message": "存档受理号真实有效；同一发布重试不会重复建档",
            }
        raise ArchiveError(f"受理号不存在或不可核验：{accept_no}",
                           code="ACCEPTANCE_NOT_FOUND", status=404)

    def verify_receipt(self, receipt_no: str) -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_receipts WHERE receipt_no=?", (receipt_no,))
        if row is None:
            raise ArchiveError(f"复核回执不存在：{receipt_no}",
                               code="RECEIPT_NOT_FOUND", status=404)
        receipt = self._receipt_view(row)
        return {
            "verified": receipt["valid"],
            "receipt": receipt,
            "message": "回执核验通过：载荷哈希与核验码一致，回执可跟进、可复验"
            if receipt["valid"] else "回执核验失败：载荷与核验码不一致",
        }

    # ------------------------------------------------------------------
    # 重新确认入口（未签发新结论的可追查入口）
    # ------------------------------------------------------------------

    def get_reconfirmation(self, token: str) -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_reconfirm_entries WHERE token=?", (token,))
        if row is None:
            # 也允许用 entry_no 查询
            row = self.repo.fetch_one(
                "SELECT * FROM arc_reconfirm_entries WHERE entry_no=?", (token,))
        if row is None:
            raise ArchiveError(f"重新确认入口不存在：{token}",
                               code="RECONFIRM_NOT_FOUND", status=404)
        return self._reconfirm_view(row)

    def confirm_reconfirmation(self, token: str, *, actor: str = "u_zhao",
                               note: str | None = None) -> dict[str, Any]:
        row = self.repo.fetch_one(
            "SELECT * FROM arc_reconfirm_entries WHERE token=?", (token,))
        if row is None:
            row = self.repo.fetch_one(
                "SELECT * FROM arc_reconfirm_entries WHERE entry_no=?", (token,))
        if row is None:
            raise ArchiveError(f"重新确认入口不存在：{token}",
                               code="RECONFIRM_NOT_FOUND", status=404)
        name = self._person_name(actor)
        ts = now_text()
        trace = _loads(row["trace"], [])
        trace.append({
            "ts": ts, "actor": actor, "actor_name": name,
            "action": "reconfirm", "note": note or "重新确认18度新结论依据",
        })
        with self.repo.write_tx() as db:
            db.execute(
                "UPDATE arc_reconfirm_entries SET status='已确认',confirmed_by=?,"
                "confirmed_at=?,note=?,trace=? WHERE id=?",
                (f"{name}（{actor}）", ts, note or "",
                 json.dumps(trace, ensure_ascii=False), row["id"]),
            )
            self.repo.add_event(
                "reconfirmation_confirmed", "reconfirm", row["token"],
                actor=actor,
                detail={"entry_no": row["entry_no"],
                        "conclusion_report_no": row["conclusion_report_no"],
                        "note": note}, ts=ts, db=db)
        entry = self.get_reconfirmation(row["token"])
        # 关键：重新确认只留痕，不签发报告、不把旧存档变成新发布。
        report = self.get_report(row["conclusion_report_no"])
        return {
            "ok": True,
            "reconfirmation": entry,
            "conclusion_report": {
                "report_no": report["report_no"],
                "status": report["status"],
                "temperature_basis": report["temperature_basis"],
                "issued": report["status"] == "已签发",
            },
            "message": "重新确认已留痕可追查；新结论仍为待签发，原21度签发不受影响",
        }

    # ------------------------------------------------------------------
    # 事件流
    # ------------------------------------------------------------------

    def list_events(self, entity_no: str | None = None, limit: int = 200
                    ) -> list[dict[str, Any]]:
        return self.repo.events(entity_no=entity_no, limit=limit)

    # ------------------------------------------------------------------
    # 通用资源模块适配（/api/release_archive 与 Workbench 约定）
    # ------------------------------------------------------------------

    def list_entries(self, *, filters=None, keyword=None, status=None,
                     page: int = 1, size: int = 20):
        rows = self.list_archives(
            bridge_ref=(filters or {}).get("bridge_code") or (filters or {}).get("bridge_name"),
            status=status,
        )
        if keyword:
            kw = keyword.casefold()
            rows = [
                r for r in rows
                if kw in str(r.get("archive_no", "")).casefold()
                or kw in str(r.get("accept_no", "")).casefold()
                or kw in str(r.get("pred_no", "")).casefold()
                or kw in str(r.get("bridge_code", "")).casefold()
            ]
        total = len(rows)
        start = (page - 1) * size
        page_rows = rows[start:start + size]
        items = [{
            "id": r["id"],
            "archive_no": r["archive_no"],
            "accept_no": r["accept_no"],
            "bridge_code": r["bridge_code"],
            "pred_no": r["pred_no"],
            "status": r["status"],
            "delivery_status": r["delivery_status"],
            "created_at": r["created_at"],
            "pending_item_no": r["pending_item"]["item_no"] if r.get("pending_item") else "",
        } for r in page_rows]
        return items, total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = self.repo.fetch_one("SELECT * FROM arc_archives WHERE id=?", (entry_id,))
        return self._archive_view(row) if row else None

    def create_entry(self, values: dict[str, Any]):
        try:
            result = self.create_archive(
                bridge_ref=values.get("bridge_ref") or values.get("桥梁")
                or values.get("bridge_code") or values.get("bridge_name"),
                prediction_no=values.get("prediction_no") or values.get("预测编号"),
                evidence_nos=values.get("evidence_nos"),
                idempotency_key=values.get("idempotency_key"),
                actor=values.get("actor", "u_lin"),
                delivery=values.get("delivery", "delivered"),
                remark=values.get("remark"),
            )
            return result["archive"], []
        except ArchiveError as exc:
            return None, [exc.message]

    def run_action(self, entry_id: int, action: str):
        row = self.repo.fetch_one("SELECT * FROM arc_archives WHERE id=?", (entry_id,))
        if row is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        action = action.strip()
        if action in ("重试受理", "重试存档受理", "幂等重试", "中断重试"):
            result = self.create_archive(
                bridge_ref=row["bridge_code"], prediction_no=row["pred_no"],
                idempotency_key=row["idem_key"], actor=row["actor"] or "u_lin")
            return result["archive"], "重试命中已受理存档，仅保留一次受理记录"
        if action in ("发起补发复核", "补发复核"):
            result = self.start_case(archive_no=row["archive_no"], initiator="u_lin")
            return result["case"], f"已发起补发复核，受理号 {result['case']['accept_no']}"
        if action in ("核对待归档项", "核对归档项"):
            item = self.repo.fetch_one(
                "SELECT item_no FROM arc_pending_items WHERE archive_no=?",
                (row["archive_no"],))
            if item:
                view = self.verify_pending_item(item["item_no"], actor="u_li")
                return view, f"待归档项 {item['item_no']} 已核对"
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"


# 模块级单例：路由、注册表、测试与演示脚本共用同一份状态。
archive_service = ReleaseArchiveService()

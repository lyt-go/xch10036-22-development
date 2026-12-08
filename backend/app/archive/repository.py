"""发布存档 / 补发复核子系统的持久化层。

所有表都建在主仓库同一个 SQLite 文件里（路径由 ``WORKBENCH_DB`` 决定，
与 ``app.store.store`` 共用），但使用独立的 ``arc_*`` 表，不占用 20 个
业务模块的 ``modules`` 记录，因此既有的模块数量与快照测试不受影响。

写操作统一走 ``write_tx`` 并以 ``BEGIN IMMEDIATE`` 串行化，配合业务层的
唯一约束（受理号 / 幂等键 / 发布版本）保证中断重试不会产生重复存档或补交。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from app.store import store


ARC_TABLES = [
    "arc_kv",
    "arc_seq",
    "arc_bridges",
    "arc_evidence",
    "arc_corrections",
    "arc_predictions",
    "arc_reports",
    "arc_archives",
    "arc_pending_items",
    "arc_reviewers",
    "arc_cases",
    "arc_applications",
    "arc_review_records",
    "arc_receipts",
    "arc_supplements",
    "arc_reconfirm_entries",
    "arc_events",
]


class ArchiveRepository:
    """arc_* 表的轻量仓储：每行业务记录以 JSON payload 兜底扩展字段。"""

    def __init__(self, db_path: Path | str | None = None):
        self.path = Path(db_path) if db_path else store.path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._create_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def write_tx(self) -> Iterator[sqlite3.Connection]:
        """写事务：立即拿写锁，成功提交，异常回滚。"""
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def read_conn(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    def _create_schema(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS arc_kv (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_seq (
                    name TEXT PRIMARY KEY,
                    next INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_bridges (
                    id INTEGER PRIMARY KEY,
                    bridge_code TEXT UNIQUE NOT NULL,
                    bridge_name TEXT UNIQUE NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_evidence (
                    id INTEGER PRIMARY KEY,
                    evidence_no TEXT UNIQUE NOT NULL,
                    bridge_code TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    evidence_name TEXT,
                    location TEXT,
                    recorded_by TEXT,
                    recorded_at TEXT,
                    temperature_c REAL,
                    reading_text TEXT,
                    status TEXT,
                    current_temperature_c REAL,
                    current_reading_text TEXT,
                    verification_status TEXT,
                    verified_by TEXT,
                    payload TEXT NOT NULL,
                    updated_at TEXT
                );
                CREATE TABLE IF NOT EXISTS arc_corrections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    evidence_no TEXT NOT NULL,
                    from_temp REAL,
                    to_temp REAL,
                    from_reading TEXT,
                    to_reading TEXT,
                    actor TEXT,
                    reason TEXT,
                    verified INTEGER NOT NULL DEFAULT 0,
                    verifier TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_predictions (
                    id INTEGER PRIMARY KEY,
                    pred_no TEXT UNIQUE NOT NULL,
                    bridge_code TEXT NOT NULL,
                    version TEXT NOT NULL,
                    model TEXT,
                    damage_type TEXT,
                    probability TEXT,
                    conclusion TEXT,
                    status TEXT,
                    audit_status TEXT,
                    approved_by TEXT,
                    approved_at TEXT,
                    evidence_nos TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_reports (
                    id INTEGER PRIMARY KEY,
                    report_no TEXT UNIQUE NOT NULL,
                    bridge_code TEXT NOT NULL,
                    report_kind TEXT NOT NULL,
                    version_label TEXT,
                    status TEXT NOT NULL,
                    temperature_basis TEXT,
                    conclusion TEXT,
                    author TEXT,
                    signer TEXT,
                    issued_at TEXT,
                    supersedes_report_no TEXT,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_archives (
                    id INTEGER PRIMARY KEY,
                    archive_no TEXT UNIQUE NOT NULL,
                    accept_no TEXT UNIQUE NOT NULL,
                    idem_key TEXT UNIQUE,
                    release_key TEXT UNIQUE NOT NULL,
                    bridge_code TEXT NOT NULL,
                    pred_no TEXT NOT NULL,
                    pred_version TEXT NOT NULL,
                    actor TEXT,
                    status TEXT NOT NULL,
                    delivery_status TEXT NOT NULL,
                    evidence_snapshot TEXT NOT NULL,
                    excluded TEXT NOT NULL,
                    conflict_flags TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_pending_items (
                    id INTEGER PRIMARY KEY,
                    item_no TEXT UNIQUE NOT NULL,
                    archive_no TEXT NOT NULL,
                    bridge_code TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    approver TEXT,
                    reviewed_at TEXT,
                    review_note TEXT,
                    evidence_nos TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_reviewers (
                    id INTEGER PRIMARY KEY,
                    user_id TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    scope_bridge TEXT,
                    active INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS arc_cases (
                    id INTEGER PRIMARY KEY,
                    case_no TEXT UNIQUE NOT NULL,
                    accept_no TEXT UNIQUE NOT NULL,
                    idem_key TEXT UNIQUE,
                    kind TEXT NOT NULL,
                    archive_no TEXT,
                    bridge_code TEXT NOT NULL,
                    original_report_no TEXT,
                    status TEXT NOT NULL,
                    initiator TEXT,
                    election TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_applications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    app_no TEXT UNIQUE NOT NULL,
                    case_no TEXT NOT NULL,
                    app_type TEXT NOT NULL,
                    election TEXT,
                    evidence_no TEXT,
                    temperature_c REAL,
                    reading_text TEXT,
                    verified INTEGER NOT NULL DEFAULT 0,
                    submitted_by TEXT,
                    submitted_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    note TEXT,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_review_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_no TEXT UNIQUE NOT NULL,
                    case_no TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reviewer_name TEXT,
                    reviewer_role TEXT,
                    action TEXT NOT NULL,
                    decision TEXT,
                    usable_for_new_conclusion INTEGER,
                    detail TEXT,
                    receipt_no TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_receipts (
                    id INTEGER PRIMARY KEY,
                    receipt_no TEXT UNIQUE NOT NULL,
                    case_no TEXT UNIQUE NOT NULL,
                    accept_no TEXT NOT NULL,
                    supplement_no TEXT,
                    report_no TEXT,
                    verify_code TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_supplements (
                    id INTEGER PRIMARY KEY,
                    supplement_no TEXT UNIQUE NOT NULL,
                    case_no TEXT NOT NULL,
                    accept_no TEXT NOT NULL,
                    original_report_no TEXT NOT NULL,
                    temperature_basis TEXT,
                    content TEXT,
                    created_by TEXT,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arc_reconfirm_entries (
                    id INTEGER PRIMARY KEY,
                    entry_no TEXT UNIQUE NOT NULL,
                    token TEXT UNIQUE NOT NULL,
                    case_no TEXT NOT NULL,
                    conclusion_report_no TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_by TEXT,
                    created_at TEXT NOT NULL,
                    confirmed_by TEXT,
                    confirmed_at TEXT,
                    note TEXT,
                    trace TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS arc_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    entity_type TEXT,
                    entity_no TEXT,
                    actor TEXT,
                    detail TEXT
                );
                """
            )

    # ----- 基础读写 -----

    def next_seq(self, name: str, db: sqlite3.Connection | None = None) -> int:
        """原子递增序列，用于生成业务单号。"""
        def _bump(conn: sqlite3.Connection) -> int:
            row = conn.execute(
                "SELECT next FROM arc_seq WHERE name=?", (name,)
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO arc_seq(name, next) VALUES (?, 2)", (name,)
                )
                return 1
            value = int(row[0])
            conn.execute(
                "UPDATE arc_seq SET next=? WHERE name=?", (value + 1, name)
            )
            return value

        if db is not None:
            return _bump(db)
        with self.write_tx() as conn:
            return _bump(conn)

    def kv_get(self, key: str, default: str | None = None) -> str | None:
        with self.read_conn() as db:
            row = db.execute("SELECT v FROM arc_kv WHERE k=?", (key,)).fetchone()
            return row["v"] if row else default

    def kv_set(self, key: str, value: str, db: sqlite3.Connection | None = None) -> None:
        sql = (
            "INSERT INTO arc_kv(k,v) VALUES(?,?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v"
        )
        if db is not None:
            db.execute(sql, (key, value))
        else:
            with self.write_tx() as conn:
                conn.execute(sql, (key, value))

    def add_event(
        self,
        kind: str,
        entity_type: str = "",
        entity_no: str = "",
        actor: str = "",
        detail: dict[str, Any] | None = None,
        ts: str | None = None,
        db: sqlite3.Connection | None = None,
    ) -> None:
        from app.archive.clock import now_text

        payload = json.dumps(detail or {}, ensure_ascii=False)
        stamp = ts or now_text()
        if db is not None:
            db.execute(
                "INSERT INTO arc_events(ts,kind,entity_type,entity_no,actor,detail)"
                " VALUES(?,?,?,?,?,?)",
                (stamp, kind, entity_type, entity_no, actor, payload),
            )
        else:
            with self.write_tx() as conn:
                conn.execute(
                    "INSERT INTO arc_events(ts,kind,entity_type,entity_no,actor,detail)"
                    " VALUES(?,?,?,?,?,?)",
                    (stamp, kind, entity_type, entity_no, actor, payload),
                )

    def events(
        self, entity_no: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        with self.read_conn() as db:
            if entity_no:
                rows = db.execute(
                    "SELECT * FROM arc_events WHERE entity_no=? "
                    "ORDER BY id DESC LIMIT ?",
                    (entity_no, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM arc_events ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [self._event_row(r) for r in rows]

    @staticmethod
    def _event_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "ts": row["ts"],
            "kind": row["kind"],
            "entity_type": row["entity_type"],
            "entity_no": row["entity_no"],
            "actor": row["actor"],
            "detail": json.loads(row["detail"] or "{}"),
        }

    def clear_scenario(self) -> None:
        """清空全部 arc_* 业务数据（测试重置 / 演示脚本重跑用）。"""
        with self.write_tx() as db:
            for table in ARC_TABLES:
                if table == "arc_kv":
                    db.execute("DELETE FROM arc_kv")
                else:
                    db.execute(f"DELETE FROM {table}")
            db.execute("DELETE FROM sqlite_sequence WHERE name LIKE 'arc_%'")

    # ----- 通用行映射 -----

    @staticmethod
    def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {key: row[key] for key in row.keys()}

    @staticmethod
    def _bindings(params: Any) -> tuple[Any, ...]:
        # 允许调用方误传单个标量（尤其字符串），统一成单元素绑定元组，
        # 避免字符串被按字符迭代导致绑定数错误。
        if isinstance(params, (str, bytes)):
            return (params,)
        return tuple(params)

    def fetch_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self.read_conn() as db:
            row = db.execute(sql, self._bindings(params)).fetchone()
            return self.row_to_dict(row) if row else None

    def fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.read_conn() as db:
            rows = db.execute(sql, self._bindings(params)).fetchall()
            return [self.row_to_dict(r) for r in rows]


repository = ArchiveRepository()

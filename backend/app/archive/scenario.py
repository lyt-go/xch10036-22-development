"""标准复核场景的种子数据。

场景（与任务叙述一一对应）：

- 目标桥 ``象山港跨海大桥``（BRID-XSG-01）与桥名相近的
  ``象山湾跨海大桥``（BRID-XSW-02）各有一套已发布预测与监测证据；
  存档按桥梁编号精确归属，相近桥的记录一律不得纳入。
- 目标桥预测 ``DAMA-XSG-01``（v1，已审核并发布）当时用于结论的监测依据
  包含温度记录 ``TEMP-XSG-01 = 21°C``；发布存档 ``ARCH-2026-0001``
  对这些证据做不可变快照（温度永久保留 21），并生成待归档项
  ``PEND-2026-0001``。首次发布响应中断未送达，受理号 ``AC-2026-0001``
  已落库——重试必须幂等返回同一份存档。
- 原 21°C 评估报告 ``REPO-XSG-2026-001`` 已正式签发（李建国签发），
  之后监测员把 live 温度更正为 18°C 并由监测复核人核实；旧存档里的
  原值 21 始终可见。
- 审核人名册覆盖归档复核、预测审核、报告审批与监测复核四类角色，
  用于回答“原申请还有谁可以审核”。
"""
from __future__ import annotations

import json
from typing import Any

from app.archive.repository import ArchiveRepository, repository

SCENARIO_VERSION = "2026-12-08-v1"
SEED_TS = "2026-12-08 09:05:00"

# 角色 / 人员
PEOPLE: list[dict[str, str]] = [
    {"user_id": "u_lin", "name": "林岚", "role": "归档复核员", "scope_bridge": ""},
    {"user_id": "u_zhou", "name": "周工", "role": "监测员", "scope_bridge": ""},
    {"user_id": "u_zhang", "name": "张丰龙", "role": "预测审核人", "scope_bridge": "BRID-XSG-01"},
    {"user_id": "u_li", "name": "李建国", "role": "报告审批人", "scope_bridge": "BRID-XSG-01"},
    {"user_id": "u_zhao", "name": "赵敏", "role": "监测复核人", "scope_bridge": ""},
]

BRIDGES: list[dict[str, Any]] = [
    {
        "bridge_code": "BRID-XSG-01",
        "bridge_name": "象山港跨海大桥",
        "bridge_no": "XSG-BRIDGE-01",
        "structure": "双塔双索面斜拉桥",
        "region": "浙江宁波",
        "status": "已建档",
        "note": "本场景目标桥：21°C 温度依据与已签发 21 度报告所属桥梁",
    },
    {
        "bridge_code": "BRID-XSW-02",
        "bridge_name": "象山湾跨海大桥",
        "bridge_no": "XSW-BRIDGE-02",
        "structure": "单跨悬索桥",
        "region": "浙江舟山",
        "status": "已建档",
        "note": "桥名与目标桥仅一字之差（港/湾），是精确归属必须排除的相近桥",
    },
]

EVIDENCE: list[dict[str, Any]] = [
    {
        "evidence_no": "TEMP-XSG-01",
        "bridge_code": "BRID-XSG-01",
        "kind": "temperature",
        "evidence_name": "主梁L/2截面箱内温度",
        "location": "象山港跨海大桥主跨L/2箱梁内",
        "recorded_by": "周工",
        "recorded_at": "2026-11-28 14:00",
        "temperature_c": 21.0,
        "reading_text": "21°C",
        "status": "原始读数",
        "current_temperature_c": 21.0,
        "current_reading_text": "21°C",
        "verification_status": "原始记录",
        "verified_by": "",
        "basis_note": "DAMA-XSG-01 v1 结论实际采用的温度依据",
    },
    {
        "evidence_no": "CABL-XSG-01",
        "bridge_code": "BRID-XSG-01",
        "kind": "cable_force",
        "evidence_name": "斜拉索索力偏差",
        "location": "XSG-C12 拉索",
        "recorded_by": "钱工",
        "recorded_at": "2026-11-28 10:30",
        "temperature_c": None,
        "reading_text": "偏差率 -3.2%",
        "status": "已测量",
        "current_temperature_c": None,
        "current_reading_text": "偏差率 -3.2%",
        "verification_status": "已核实",
        "verified_by": "赵敏",
        "basis_note": "DAMA-XSG-01 v1 结论实际采用的索力依据",
    },
    {
        "evidence_no": "CRAC-XSG-01",
        "bridge_code": "BRID-XSG-01",
        "kind": "crack",
        "evidence_name": "主梁裂缝宽度",
        "location": "主梁L/4截面底板",
        "recorded_by": "刘技师",
        "recorded_at": "2026-11-27 16:20",
        "temperature_c": None,
        "reading_text": "裂缝宽度 0.11mm",
        "status": "稳定",
        "current_temperature_c": None,
        "current_reading_text": "裂缝宽度 0.11mm",
        "verification_status": "已核实",
        "verified_by": "赵敏",
        "basis_note": "DAMA-XSG-01 v1 结论实际采用的裂缝依据",
    },
    {
        "evidence_no": "TEMP-XSW-01",
        "bridge_code": "BRID-XSW-02",
        "kind": "temperature",
        "evidence_name": "加劲梁顶板温度",
        "location": "象山湾跨海大桥加劲梁顶板",
        "recorded_by": "吴工",
        "recorded_at": "2026-11-28 13:00",
        "temperature_c": 23.5,
        "reading_text": "23.5°C",
        "status": "温差正常",
        "current_temperature_c": 23.5,
        "current_reading_text": "23.5°C",
        "verification_status": "已核实",
        "verified_by": "赵敏",
        "basis_note": "相近桥 DAMA-XSW-01 的温度依据，绝不可纳入目标桥存档",
    },
    {
        "evidence_no": "CABL-XSW-01",
        "bridge_code": "BRID-XSW-02",
        "kind": "cable_force",
        "evidence_name": "主缆索力偏差",
        "location": "XSW-M03 主缆",
        "recorded_by": "钱海",
        "recorded_at": "2026-11-28 11:00",
        "temperature_c": None,
        "reading_text": "偏差率 1.8%",
        "status": "偏差正常",
        "current_temperature_c": None,
        "current_reading_text": "偏差率 1.8%",
        "verification_status": "已核实",
        "verified_by": "赵敏",
        "basis_note": "相近桥证据",
    },
]

PREDICTIONS: list[dict[str, Any]] = [
    {
        "pred_no": "DAMA-XSG-01",
        "bridge_code": "BRID-XSG-01",
        "version": "v1",
        "model": "LSTM-温度耦合预测v3",
        "damage_type": "主梁温度效应与斜拉索疲劳",
        "probability": "68.2%",
        "conclusion": (
            "以箱梁温度21°C实测序列为关键输入，结合索力偏差-3.2%、"
            "裂缝0.11mm稳定，预测未来6个月斜拉索疲劳概率68.2%，"
            "温度效应处于设计包络内，建议持续监测并按季度复核。"
        ),
        "status": "已发布",
        "audit_status": "已审核",
        "approved_by": "李建国",
        "approved_at": "2026-11-30 15:00",
        "released_at": "2026-11-30 15:20",
        "evidence_nos": ["TEMP-XSG-01", "CABL-XSG-01", "CRAC-XSG-01"],
    },
    {
        "pred_no": "DAMA-XSW-01",
        "bridge_code": "BRID-XSW-02",
        "version": "v1",
        "model": "Transformer-多特征融合",
        "damage_type": "主缆腐蚀扩展",
        "probability": "31.4%",
        "conclusion": "象山湾跨海大桥主缆腐蚀扩展概率31.4%，温度23.5°C等依据正常，按年度跟踪。",
        "status": "已发布",
        "audit_status": "已审核",
        "approved_by": "李建国",
        "approved_at": "2026-11-30 16:00",
        "released_at": "2026-11-30 16:10",
        "evidence_nos": ["TEMP-XSW-01", "CABL-XSW-01"],
    },
]

ORIGINAL_REPORT: dict[str, Any] = {
    "report_no": "REPO-XSG-2026-001",
    "bridge_code": "BRID-XSG-01",
    "report_kind": "issued_original",
    "version_label": "v1（温度依据21°C）",
    "status": "已签发",
    "temperature_basis": "21°C",
    "conclusion": (
        "《象山港跨海大桥2026年11月季度安全评估报告》：依据箱梁温度21°C、"
        "索力偏差-3.2%、裂缝宽度0.11mm等实测证据，评定 B级-结构安全，"
        "斜拉索疲劳概率68.2%需持续关注。本报告已正式签发，温度结论固定为21度。"
    ),
    "author": "张丰龙",
    "signer": "李建国",
    "issued_at": "2026-12-01 10:30:00",
    "supersedes_report_no": "",
}

ARCHIVE_NO = "ARCH-2026-0001"
ARCHIVE_ACCEPT_NO = "AC-2026-0001"
PENDING_ITEM_NO = "PEND-2026-0001"


def _evidence_snapshot(ev: dict[str, Any], captured_at: str) -> dict[str, Any]:
    """存档证据快照：只冻结当时用于结论的读数，后续 live 更正不影响快照。"""
    return {
        "evidence_no": ev["evidence_no"],
        "bridge_code": ev["bridge_code"],
        "bridge_name": next(
            b["bridge_name"] for b in BRIDGES if b["bridge_code"] == ev["bridge_code"]
        ),
        "kind": ev["kind"],
        "evidence_name": ev["evidence_name"],
        "location": ev["location"],
        "recorded_by": ev["recorded_by"],
        "recorded_at": ev["recorded_at"],
        "temperature_captured": ev["temperature_c"],
        "reading_captured": ev["reading_text"],
        "verification_status_at_capture": ev["verification_status"],
        "basis_note": ev["basis_note"],
        "captured_at": captured_at,
        "immutable": True,
    }


def bootstrap(repo: ArchiveRepository | None = None, *, force: bool = False) -> None:
    """幂等写入标准场景。``force=True`` 先清空再播种（测试重置用）。"""
    repo = repo or repository
    if force:
        repo.clear_scenario()

    version = repo.kv_get("scenario_version")
    if version == SCENARIO_VERSION and not force:
        return

    with repo.write_tx() as db:
        repo.kv_set("scenario_version", SCENARIO_VERSION, db=db)
        repo.kv_set("archive_query_mode", "normal", db=db)

        # 单号序列：种子已占用各序列的 1 号；报告种子占用 REPO-XSG-2026-001。
        for seq_name in ("archive", "archive_accept", "pending", "report"):
            db.execute(
                "INSERT INTO arc_seq(name,next) VALUES(?,?) "
                "ON CONFLICT(name) DO UPDATE SET next=excluded.next",
                (seq_name, 2),
            )

        for bridge in BRIDGES:
            db.execute(
                "INSERT OR IGNORE INTO arc_bridges(id,bridge_code,bridge_name,payload)"
                " VALUES(?,?,?,?)",
                (
                    1 if bridge["bridge_code"] == "BRID-XSG-01" else 2,
                    bridge["bridge_code"],
                    bridge["bridge_name"],
                    json.dumps(bridge, ensure_ascii=False),
                ),
            )

        for idx, ev in enumerate(EVIDENCE, start=1):
            db.execute(
                "INSERT OR IGNORE INTO arc_evidence("
                "id,evidence_no,bridge_code,kind,evidence_name,location,"
                "recorded_by,recorded_at,temperature_c,reading_text,status,"
                "current_temperature_c,current_reading_text,verification_status,"
                "verified_by,payload,updated_at) VALUES("
                "?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    idx,
                    ev["evidence_no"],
                    ev["bridge_code"],
                    ev["kind"],
                    ev["evidence_name"],
                    ev["location"],
                    ev["recorded_by"],
                    ev["recorded_at"],
                    ev["temperature_c"],
                    ev["reading_text"],
                    ev["status"],
                    ev["current_temperature_c"],
                    ev["current_reading_text"],
                    ev["verification_status"],
                    ev["verified_by"],
                    json.dumps(ev, ensure_ascii=False),
                    SEED_TS,
                ),
            )

        for idx, pred in enumerate(PREDICTIONS, start=1):
            db.execute(
                "INSERT OR IGNORE INTO arc_predictions("
                "id,pred_no,bridge_code,version,model,damage_type,probability,"
                "conclusion,status,audit_status,approved_by,approved_at,"
                "evidence_nos,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    idx,
                    pred["pred_no"],
                    pred["bridge_code"],
                    pred["version"],
                    pred["model"],
                    pred["damage_type"],
                    pred["probability"],
                    pred["conclusion"],
                    pred["status"],
                    pred["audit_status"],
                    pred["approved_by"],
                    pred["approved_at"],
                    json.dumps(pred["evidence_nos"], ensure_ascii=False),
                    json.dumps(pred, ensure_ascii=False),
                ),
            )

        db.execute(
            "INSERT OR IGNORE INTO arc_reports("
            "id,report_no,bridge_code,report_kind,version_label,status,"
            "temperature_basis,conclusion,author,signer,issued_at,"
            "supersedes_report_no,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                1,
                ORIGINAL_REPORT["report_no"],
                ORIGINAL_REPORT["bridge_code"],
                ORIGINAL_REPORT["report_kind"],
                ORIGINAL_REPORT["version_label"],
                ORIGINAL_REPORT["status"],
                ORIGINAL_REPORT["temperature_basis"],
                ORIGINAL_REPORT["conclusion"],
                ORIGINAL_REPORT["author"],
                ORIGINAL_REPORT["signer"],
                ORIGINAL_REPORT["issued_at"],
                "",
                json.dumps(ORIGINAL_REPORT, ensure_ascii=False),
            ),
        )

        for idx, person in enumerate(PEOPLE, start=1):
            db.execute(
                "INSERT OR IGNORE INTO arc_reviewers(id,user_id,name,role,"
                "scope_bridge,active) VALUES(?,?,?,?,?,1)",
                (idx, person["user_id"], person["name"], person["role"],
                 person["scope_bridge"] or None),
            )

        target_pred = PREDICTIONS[0]
        target_ev = [e for e in EVIDENCE if e["evidence_no"] in target_pred["evidence_nos"]]
        snapshot = [_evidence_snapshot(e, SEED_TS) for e in target_ev]
        excluded = [
            {
                "evidence_no": "TEMP-XSW-01",
                "pred_no": "DAMA-XSW-01",
                "bridge_code": "BRID-XSW-02",
                "bridge_name": "象山湾跨海大桥",
                "reason": "桥名与目标桥相近（象山港/象山湾），但桥梁编号不同；"
                          "按桥梁编号精确归属，不得纳入同桥存档",
            },
            {
                "evidence_no": "CABL-XSW-01",
                "pred_no": "DAMA-XSW-01",
                "bridge_code": "BRID-XSW-02",
                "bridge_name": "象山湾跨海大桥",
                "reason": "相近桥的索力证据，桥梁编号不一致，已排除",
            },
        ]
        archive_payload = {
            "archive_no": ARCHIVE_NO,
            "accept_no": ARCHIVE_ACCEPT_NO,
            "release": {
                "pred_no": target_pred["pred_no"],
                "version": target_pred["version"],
                "model": target_pred["model"],
                "conclusion": target_pred["conclusion"],
                "approved_by": target_pred["approved_by"],
                "approved_at": target_pred["approved_at"],
                "released_at": target_pred["released_at"],
            },
            "bridge": BRIDGES[0],
            "evidence_snapshot": snapshot,
            "excluded": excluded,
            "note": "首次发布受理时客户端响应中断，存档已落库；重试凭幂等键只返回本存档",
        }
        db.execute(
            "INSERT OR IGNORE INTO arc_archives("
            "id,archive_no,accept_no,idem_key,release_key,bridge_code,pred_no,"
            "pred_version,actor,status,delivery_status,evidence_snapshot,excluded,"
            "conflict_flags,created_at,payload) VALUES("
            "1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ARCHIVE_NO,
                ARCHIVE_ACCEPT_NO,
                f"release:{target_pred['pred_no']}@{target_pred['version']}:first-accept",
                f"{target_pred['pred_no']}@{target_pred['version']}",
                "BRID-XSG-01",
                target_pred["pred_no"],
                target_pred["version"],
                "u_lin",
                "已受理",
                "响应未送达",
                json.dumps(snapshot, ensure_ascii=False),
                json.dumps(excluded, ensure_ascii=False),
                json.dumps([], ensure_ascii=False),
                SEED_TS,
                json.dumps(archive_payload, ensure_ascii=False),
            ),
        )

        pending_payload = {
            "item_no": PENDING_ITEM_NO,
            "archive_no": ARCHIVE_NO,
            "bridge_name": BRIDGES[0]["bridge_name"],
            "evidence_nos": target_pred["evidence_nos"],
            "readings": [
                {"evidence_no": s["evidence_no"], "reading": s["reading_captured"]}
                for s in snapshot
            ],
        }
        db.execute(
            "INSERT OR IGNORE INTO arc_pending_items("
            "id,item_no,archive_no,bridge_code,title,status,approver,"
            "reviewed_at,review_note,evidence_nos,created_at,payload) "
            "VALUES(1,?,?,?,?,?,?,?,?,?,?,?)",
            (
                PENDING_ITEM_NO,
                ARCHIVE_NO,
                "BRID-XSG-01",
                f"{BRIDGES[0]['bridge_name']} {target_pred['pred_no']} v1 发布存档待核对",
                "待核对",
                None,
                None,
                None,
                json.dumps(target_pred["evidence_nos"], ensure_ascii=False),
                SEED_TS,
                json.dumps(pending_payload, ensure_ascii=False),
            ),
        )

        repo.add_event(
            "archive_accepted",
            "archive",
            ARCHIVE_NO,
            actor="u_lin",
            detail={
                "accept_no": ARCHIVE_ACCEPT_NO,
                "release_key": f"{target_pred['pred_no']}@{target_pred['version']}",
                "evidence_count": len(snapshot),
                "excluded_similar_bridge_records": len(excluded),
            },
            ts=SEED_TS,
            db=db,
        )
        repo.add_event(
            "release_response_lost",
            "archive",
            ARCHIVE_NO,
            actor="system",
            detail={
                "delivery_status": "响应未送达",
                "note": "发布响应在回程中断；存档受理已 durable 落库，等待幂等重试",
            },
            ts="2026-12-08 09:11:00",
            db=db,
        )


def reset_scenario(repo: ArchiveRepository | None = None) -> None:
    """测试/演示用：清空并恢复标准初始场景。"""
    bootstrap(repo or repository, force=True)

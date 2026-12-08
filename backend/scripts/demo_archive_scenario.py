#!/usr/bin/env python3
"""发布存档 / 补发复核标准场景演练脚本。

两种运行方式：

1. 服务层直连（默认，使用独立临时库，不影响运行期数据库）：
       cd backend && .venv/bin/python scripts/demo_archive_scenario.py

2. 对已启动的后端走真实 HTTP（先 ./run.sh 或 uvicorn app.main:app）：
       .venv/bin/python scripts/demo_archive_scenario.py --base-url http://127.0.0.1:8000

脚本按任务叙述的顺序走完整条链路，并对每个关键不变量做断言；
任何一步失败都会以非零码退出。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

# 服务层模式：在导入 app 之前指定独立数据库，避免污染 runtime/。
if "--base-url" not in sys.argv:
    os.environ.setdefault(
        "WORKBENCH_DB",
        str(Path(tempfile.mkdtemp(prefix="arc_demo_")) / "demo.sqlite3"),
    )
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TARGET_BRIDGE = "BRID-XSG-01"
ARCHIVE_NO = "ARCH-2026-0001"
ARCHIVE_ACCEPT = "AC-2026-0001"
PENDING_NO = "PEND-2026-0001"
ORIGINAL_REPORT = "REPO-XSG-2026-001"
TEMP_NO = "TEMP-XSG-01"

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {label}" + (f" — {detail}" if detail and not condition else ""))
    if not condition:
        failures.append(label)


# ---------------------------------------------------------------------------
# HTTP 驱动
# ---------------------------------------------------------------------------

class HttpDriver:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")

    def call(self, method: str, path: str, body=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.base + path, data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body):
        return self.call("POST", path, body)


def run_http(base_url: str) -> int:
    d = HttpDriver(base_url)

    code, p = d.post("/api/archive/archives",
                     {"bridge_ref": TARGET_BRIDGE, "prediction_no": "DAMA-XSG-01"})
    check("存档重试幂等（同发布只一份）", code == 200 and p["replayed"] is True
          and p["archive"]["archive_no"] == ARCHIVE_NO, f"{code} {p}")

    code, p = d.get(f"/api/archive/pending/{PENDING_NO}")
    reading = next(r for r in p["item"]["readings"] if r["evidence_no"] == TEMP_NO)
    check("待归档项可查真实读数（存档21）",
          reading["archived_reading"] == "21°C" and reading["live_reading"] == "21°C")
    code, _ = d.post(f"/api/archive/pending/{PENDING_NO}/verify",
                     {"actor": "u_li", "decision": "pass"})
    check("审批者核对待归档项", code == 200)

    code, p = d.post("/api/archive/cases",
                     {"archive_no": ARCHIVE_NO, "kind": "reissue_21", "initiator": "u_lin"})
    case = p["case"]
    cn, bf = case["case_no"], case["accept_no"]
    check("系统正常取得可核验补发受理号",
          code == 200 and cn == "FH-2026-0001" and bf == "BF-2026-0001", f"{code}")
    code, p = d.get(f"/api/archive/acceptances/{bf}/verify")
    check("补发受理号可核验", code == 200 and p["item"]["verified"] is True)

    code, p = d.post(f"/api/archive/cases/{cn}/applications",
                     {"app_type": "continue_original_temperature", "actor": "u_lin"})
    check("未显式选择原温度被拒绝(409)",
          code == 409 and p["detail"]["code"] == "ORIGINAL_TEMPERATURE_ELECTION_REQUIRED")

    code, p = d.post(f"/api/archive/cases/{cn}/applications",
                     {"app_type": "continue_original_temperature", "actor": "u_lin",
                      "election": "continue_original"})
    check("显式选择沿用原温度21", code == 200 and p["application"]["reading_text"] == "21°C")

    code, p = d.post(f"/api/archive/evidence/{TEMP_NO}/correct",
                     {"temperature_c": 18.0, "actor": "u_zhou", "verifier": "u_zhao"})
    check("监测更正温度21→18并核实", code == 200 and p["item"]["current_reading_text"] == "18°C")

    code, p = d.post(f"/api/archive/cases/{cn}/applications",
                     {"app_type": "new_evidence", "actor": "u_zhang", "evidence_no": TEMP_NO})
    check("同一复核收到已核实18新证据",
          code == 200 and p["application"]["temperature_c"] == 18.0 and p["application"]["verified"])

    d.post("/api/archive/system/query-mode", {"mode": "recovering"})
    code, p = d.get(f"/api/archive/archives/{ARCHIVE_NO}")
    check("查询恢复中降级可读", code == 200 and p["item"]["query_degraded"] is True)
    d.post("/api/archive/system/query-mode", {"mode": "down"})
    code, _ = d.get(f"/api/archive/archives/{ARCHIVE_NO}")
    check("查询未恢复时存档详情503", code == 503)
    code, _ = d.get(f"/api/archive/acceptances/{bf}/verify")
    check("受理号通道不受查询故障影响", code == 200)

    code, p = d.post(f"/api/archive/acceptances/{bf}/review",
                     {"reviewer_id": "u_lin", "decision": "approve",
                      "usable_for_new_conclusion": True, "note": "查询未恢复当场复核"})
    rr = p["review_result"]
    hz, bj = rr["receipt"]["receipt_no"], rr["supplement_no"]
    check("凭原受理当场取得有效回执并补交21",
          code == 200 and hz == "HZ-2026-0001" and bj == "BJ-2026-0001"
          and rr["receipt"]["valid"] is True and rr["receipt"]["payload"]["temperature_basis_used"] == "21°C")
    code, p = d.get(f"/api/archive/receipts/{hz}/verify")
    check("回执哈希可复验", code == 200 and p["verified"] is True)

    code, p = d.post(f"/api/archive/acceptances/{bf}/review",
                     {"reviewer_id": "u_lin", "decision": "approve"})
    check("断线按原受理号重试幂等",
          code == 200 and p["replayed"] is True
          and p["review_result"]["receipt"]["receipt_no"] == hz)
    code, p = d.get("/api/archive/overview")
    check("补交/回执各仅一份",
          p["state"]["counts"]["supplements"] == 1 and p["state"]["counts"]["receipts"] == 1)

    code, p = d.get(f"/api/archive/cases/{cn}/reviewers")
    remaining = {r["user_id"] for r in p["item"]["remaining_reviewers"]}
    check("再次进入可查剩余审核人", remaining == {"u_zhang", "u_li", "u_zhao"}, str(remaining))
    code, p = d.post(f"/api/archive/cases/{cn}/review",
                     {"reviewer_id": "u_li", "decision": "approve", "note": "会签"})
    check("其他审核人可会签且不新增回执", code == 200 and p.get("countersign") is True)
    code, p = d.post(f"/api/archive/cases/{cn}/review",
                     {"reviewer_id": "u_zhou", "decision": "approve"})
    check("非面板审核人被拒403", code == 403)

    d.post("/api/archive/system/query-mode", {"mode": "normal"})
    code, p = d.post("/api/archive/cases",
                     {"kind": "new_18", "bridge_ref": TARGET_BRIDGE,
                      "initiator": "u_zhang", "idempotency_key": "demo-new18"})
    cn2 = p["case"]["case_no"]
    check("为18度发起独立新审核", code == 200 and cn2 == "FH-2026-0002")
    d.post(f"/api/archive/cases/{cn2}/applications",
           {"app_type": "new_evidence", "actor": "u_zhang", "evidence_no": TEMP_NO})
    code, p = d.post(f"/api/archive/cases/{cn2}/review",
                     {"reviewer_id": "u_li", "decision": "approve"})
    out = p["review_result"]
    token = out["reconfirmation"]["token"]
    check("18新结论待签发且有重新确认入口",
          out["new_conclusion"]["report_no"] == "REPO-XSG-2026-002"
          and out["new_conclusion"]["status"] == "待签发")
    code, p = d.post(f"/api/archive/reconfirm/{token}/confirm",
                     {"actor": "u_zhao", "note": "重新确认18度"})
    check("重新确认留痕但不签发",
          code == 200 and p["reconfirmation"]["status"] == "已确认"
          and p["conclusion_report"]["status"] == "待签发")

    code, p = d.get(f"/api/archive/reports/{ORIGINAL_REPORT}")
    check("原21度签发未被改写且仅有一份补交",
          p["item"]["status"] == "已签发" and p["item"]["temperature_basis"] == "21°C"
          and len(p["item"]["supplements"]) == 1)
    code, p = d.get(f"/api/archive/eligibility?bridge={TARGET_BRIDGE}")
    check("已发布/待审资格分别核对",
          [x["report_no"] for x in p["eligibility"]["published"]] == [ORIGINAL_REPORT]
          and [x["report_no"] for x in p["eligibility"]["pending_review"]["conclusions"]]
          == ["REPO-XSG-2026-002"])

    return _summary()


# ---------------------------------------------------------------------------
# 服务层驱动
# ---------------------------------------------------------------------------

def run_service() -> int:
    from app.services.release_archive import ArchiveError, archive_service as svc

    svc.reset_scenario()
    svc.set_query_mode("normal")

    arch = svc.get_archive(ARCHIVE_NO)
    check("种子存档快照保留21°C且仅含目标桥证据",
          any(s["evidence_no"] == TEMP_NO and s["reading_captured"] == "21°C"
              for s in arch["evidence_snapshot"])
          and all(s["bridge_code"] == TARGET_BRIDGE for s in arch["evidence_snapshot"]))
    check("相近桥记录已排除",
          any(e["evidence_no"] == "TEMP-XSW-01" for e in arch["excluded"]))

    retry = svc.create_archive(bridge_ref=TARGET_BRIDGE, prediction_no="DAMA-XSG-01")
    check("同发布重试只记一次", retry["replayed"] is True
          and retry["archive"]["archive_no"] == ARCHIVE_NO
          and len(svc.list_archives()) == 1)

    started = svc.start_case(archive_no=ARCHIVE_NO, kind="reissue_21")
    cn, bf = started["case"]["case_no"], started["case"]["accept_no"]
    check("补发受理号 BF-2026-0001", cn == "FH-2026-0001" and bf == "BF-2026-0001")

    try:
        svc.submit_application(cn, "continue_original_temperature", actor="u_lin")
        check("缺少显式选择应报错", False)
    except ArchiveError as exc:
        check("缺少显式选择应报错", exc.code == "ORIGINAL_TEMPERATURE_ELECTION_REQUIRED")

    svc.submit_application(cn, "continue_original_temperature",
                          actor="u_lin", election="continue_original")
    svc.correct_evidence(TEMP_NO, 18.0, actor="u_zhou", verifier="u_zhao")
    svc.submit_application(cn, "new_evidence", actor="u_zhang", evidence_no=TEMP_NO)
    check("同一案件双材料与冲突",
          len(svc.get_case(cn)["conflicts"]) >= 2)

    svc.set_query_mode("down")
    try:
        svc.get_archive(ARCHIVE_NO)
        check("查询未恢复应503", False)
    except ArchiveError as exc:
        check("查询未恢复应503", exc.status == 503)

    result = svc.review_case(accept_no=bf, reviewer_id="u_lin", decision="approve",
                             usable_for_new_conclusion=True)
    receipt = result["review_result"]["receipt"]
    hz = receipt["receipt_no"]
    check("当场取得有效回执与补交",
          result["replayed"] is False and hz == "HZ-2026-0001"
          and result["review_result"]["supplement_no"] == "BJ-2026-0001"
          and receipt["valid"])

    again = svc.review_case(accept_no=bf, reviewer_id="u_lin", decision="approve")
    check("受理号重试幂等", again["replayed"] is True
          and again["review_result"]["receipt"]["receipt_no"] == hz)
    check("计数唯一",
          svc.get_system_state()["counts"]["receipts"] == 1
          and svc.get_system_state()["counts"]["supplements"] == 1)

    remaining = {r["user_id"] for r in svc.list_reviewers(cn)["remaining_reviewers"]}
    check("剩余审核人可查", remaining == {"u_zhang", "u_li", "u_zhao"})
    svc.review_case(case_no=cn, reviewer_id="u_li", decision="approve")

    svc.set_query_mode("normal")
    c2 = svc.start_case(kind="new_18", bridge_ref=TARGET_BRIDGE, initiator="u_zhang",
                        idempotency_key="demo-new18")["case"]
    svc.submit_application(c2["case_no"], "new_evidence", actor="u_zhang", evidence_no=TEMP_NO)
    r2 = svc.review_case(case_no=c2["case_no"], reviewer_id="u_li", decision="approve")
    token = r2["review_result"]["reconfirmation"]["token"]
    report_no = r2["review_result"]["new_conclusion"]["report_no"]
    check("18独立新审核产出待签发结论", report_no == "REPO-XSG-2026-002"
          and r2["review_result"]["new_conclusion"]["status"] == "待签发")
    svc.confirm_reconfirmation(token, actor="u_zhao")
    original = svc.get_report(ORIGINAL_REPORT)
    check("原21签发不变、旧存档未变成发布",
          original["status"] == "已签发" and original["temperature_basis"] == "21°C"
          and len(original["supplements"]) == 1
          and {r["report_no"] for r in svc.list_reports()}
          == {ORIGINAL_REPORT, "REPO-XSG-2026-002"})
    return _summary()


def _summary() -> int:
    print("\n" + ("=" * 60))
    if failures:
        print(f"场景演练失败 {len(failures)} 项：")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("标准复核场景全部断言通过 ✓")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="发布存档/补发复核场景演练")
    parser.add_argument("--base-url", default=None,
                        help="对运行中的 HTTP 服务演练，如 http://127.0.0.1:8000")
    args = parser.parse_args()
    if args.base_url:
        return run_http(args.base_url)
    return run_service()


if __name__ == "__main__":
    raise SystemExit(main())

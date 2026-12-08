"""发布存档 / 补发复核场景测试。

用例把任务叙述中的每一条可核对要求固化为断言：

- 同桥已审核预测发布存档只保存当时用于结论的证据，桥名相近桥的记录不纳入；
- 同一发布中断重试只记一次已受理存档（受理号幂等）；
- 发布结果进入带证据关联的待归档清单，审批者可打开原项查真实读数；
- 存档受理但响应未到达、温度 21→18 更正后，已签发与待审资格分别可核对；
- 从旧存档发起补发必须显式选择沿用原温度，存档只保证原值可见；
- 同一复核案件同时收到原温度沿用申请与已核实 18 度新证据；
- 查询未恢复时凭原补发受理号当场取得有效复核回执，重试不产生第二份补交/发布；
- 18 度另立独立新审核，不改原签发，新结论待签发且有可追查重新确认入口；
- 再次进入可查清剩余可审核人；旧存档不会变成新发布。

运行：
    cd backend && .venv/bin/pytest tests/test_release_archive.py -q
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# 单独运行本文件时使用独立临时库；与全套件一起运行时 reset 夹具会重建 arc 场景。
_tmp = tempfile.mkdtemp(prefix="test_arc_")
os.environ.setdefault("WORKBENCH_DB", os.path.join(_tmp, "arc.sqlite3"))

import pytest
from fastapi import HTTPException

from app.store import store
from app.services import service_for
from app.services.release_archive import ArchiveError, archive_service
from app.services.reissue_review import ReissueReviewService
from app.routers.archive import (
    ArchiveCreateBody,
    ApplicationBody,
    ReviewBody,
    create_archive as http_create_archive,
    review_by_acceptance as http_review_by_acceptance,
)


TARGET_BRIDGE = "BRID-XSG-01"
TARGET_NAME = "象山港跨海大桥"
TWIN_NAME = "象山湾跨海大桥"
ARCHIVE_NO = "ARCH-2026-0001"
ARCHIVE_ACCEPT = "AC-2026-0001"
PENDING_NO = "PEND-2026-0001"
ORIGINAL_REPORT = "REPO-XSG-2026-001"
TEMP_NO = "TEMP-XSG-01"


@pytest.fixture(autouse=True)
def pristine_scenario():
    archive_service.reset_scenario()
    archive_service.set_query_mode("normal", actor="test")
    yield archive_service
    archive_service.reset_scenario()


class TestReleaseArchiveSeedAndIsolation:
    def test_seed_contains_21_archive_and_similar_bridge_trap(self):
        arch = archive_service.get_archive(ARCHIVE_NO)
        assert arch["accept_no"] == ARCHIVE_ACCEPT
        temps = {
            s["evidence_no"]: s
            for s in arch["evidence_snapshot"] if s["kind"] == "temperature"
        }
        assert temps[TEMP_NO]["reading_captured"] == "21°C"
        assert temps[TEMP_NO]["temperature_captured"] == 21.0
        # 存档证据全部精确属于目标桥
        assert all(s["bridge_code"] == TARGET_BRIDGE
                   for s in arch["evidence_snapshot"])
        excluded_nos = {e["evidence_no"] for e in arch["excluded"]}
        assert "TEMP-XSW-01" in excluded_nos and "CABL-XSW-01" in excluded_nos
        # 相近桥自身确实有一套独立的已发布预测与证据
        twin_preds = archive_service.list_predictions(TWIN_NAME)
        assert len(twin_preds) == 1 and twin_preds[0]["pred_no"] == "DAMA-XSW-01"

    def test_fuzzy_bridge_name_is_rejected_not_fuzzy_matched(self):
        with pytest.raises(ArchiveError) as exc:
            archive_service.resolve_bridge("象山湾跨海")
        assert exc.value.code == "BRIDGE_NOT_EXACT"
        similar = {s["bridge_name"] for s in exc.value.details["similar"]}
        assert {TARGET_NAME, TWIN_NAME} <= similar
        # 完整精确名称与编号可用
        assert archive_service.resolve_bridge(TARGET_NAME)["bridge_code"] == TARGET_BRIDGE
        assert archive_service.resolve_bridge(TARGET_BRIDGE)["bridge_name"] == TARGET_NAME

    def test_cross_bridge_prediction_cannot_be_archived_for_target(self):
        with pytest.raises(ArchiveError) as exc:
            archive_service.create_archive(
                bridge_ref=TARGET_BRIDGE, prediction_no="DAMA-XSW-01")
        assert exc.value.code == "PREDICTION_BRIDGE_MISMATCH"
        # 仍只有种子那一份存档
        assert len(archive_service.list_archives()) == 1

    def test_explicit_cross_bridge_evidence_is_excluded(self):
        # 种子发布 DAMA-XSG-01 已按 release_key 受理（幂等），这里构造一个
        # 新的已审核预测发布，其依据清单里混入相近桥证据，验证快照精确隔离。
        repo = archive_service.repo
        with repo.write_tx() as db:
            db.execute(
                "INSERT INTO arc_predictions("
                "id,pred_no,bridge_code,version,model,damage_type,probability,"
                "conclusion,status,audit_status,approved_by,approved_at,"
                "evidence_nos,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (99, "DAMA-XSG-99", TARGET_BRIDGE, "v9", "测试模型", "测试损伤",
                 "10%", "隔离测试结论", "已发布", "已审核", "李建国", "2026-12-08",
                 '["TEMP-XSG-01"]', '{"pred_no":"DAMA-XSG-99"}'))
        result = archive_service.create_archive(
            bridge_ref=TARGET_BRIDGE,
            prediction_no="DAMA-XSG-99",
            evidence_nos=[TEMP_NO, "TEMP-XSW-01", "CABL-XSG-01"],
            idempotency_key="test-cross-evidence-1",
        )
        arch = result["archive"]
        assert result["replayed"] is False
        snapshot_nos = {s["evidence_no"] for s in arch["evidence_snapshot"]}
        assert TEMP_NO in snapshot_nos and "CABL-XSG-01" in snapshot_nos
        assert "TEMP-XSW-01" not in snapshot_nos
        assert all(s["bridge_code"] == TARGET_BRIDGE
                   for s in arch["evidence_snapshot"])
        excluded = {e["evidence_no"]: e for e in arch["excluded"]}
        assert "TEMP-XSW-01" in excluded
        assert excluded["TEMP-XSW-01"]["bridge_code"] == "BRID-XSW-02"
        # 该新存档也生成了自己的待归档项
        assert arch["pending_item"] is not None
        assert arch["pending_item"]["status"] == "待核对"

    def test_same_release_retry_records_archive_once(self):
        first = archive_service.create_archive(
            bridge_ref=TARGET_NAME, prediction_no="DAMA-XSG-01")
        assert first["replayed"] is True  # 种子已按同一 release_key 受理
        assert first["archive"]["archive_no"] == ARCHIVE_NO
        assert first["archive"]["accept_no"] == ARCHIVE_ACCEPT
        # 显式幂等键重试同样命中
        again = archive_service.create_archive(
            bridge_ref=TARGET_BRIDGE, prediction_no="DAMA-XSG-01",
            idempotency_key="release:DAMA-XSG-01@v1:first-accept")
        assert again["replayed"] is True
        assert again["archive"]["accept_no"] == ARCHIVE_ACCEPT
        assert len(archive_service.list_archives()) == 1
        verified = archive_service.verify_acceptance(ARCHIVE_ACCEPT)
        assert verified["verified"] is True
        assert verified["acceptance_type"] == "archive_acceptance"


class TestPendingArchiveQueue:
    def test_pending_item_shows_real_readings_and_approver_can_check(self):
        item = archive_service.get_pending_item(PENDING_NO)
        assert item["status"] == "待核对"
        temp = next(r for r in item["readings"] if r["evidence_no"] == TEMP_NO)
        assert temp["archived_reading"] == "21°C"
        assert temp["live_reading"] == "21°C"
        assert temp["temperature_changed"] is False

        checked = archive_service.verify_pending_item(
            PENDING_NO, actor="u_li", decision="pass", note="证据与存档一致")
        assert checked["status"] == "已核对"
        assert "李建国" in checked["approver"]

        listing = archive_service.list_pending_items(status="已核对")
        assert any(i["item_no"] == PENDING_NO for i in listing)


class TestTemperatureCorrectionAndElection:
    def test_correction_changes_live_but_archive_keeps_21(self):
        ev = archive_service.correct_evidence(
            TEMP_NO, 18.0, actor="u_zhou", reason="标定修正", verifier="u_zhao")
        assert ev["current_reading_text"] == "18°C"
        assert ev["verification_status"] == "已核实"
        assert ev["corrections"][-1]["from_temperature_c"] == 21.0
        assert ev["corrections"][-1]["to_temperature_c"] == 18.0

        arch = archive_service.get_archive(ARCHIVE_NO)
        snap = next(s for s in arch["evidence_snapshot"]
                    if s["evidence_no"] == TEMP_NO)
        assert snap["reading_captured"] == "21°C"
        assert snap["temperature_captured"] == 21.0

        item = archive_service.get_pending_item(PENDING_NO)
        reading = next(r for r in item["readings"] if r["evidence_no"] == TEMP_NO)
        assert reading["archived_reading"] == "21°C"
        assert reading["live_reading"] == "18°C"
        assert reading["temperature_changed"] is True

    def test_election_is_explicit_and_server_attaches_archived_value(self):
        started = archive_service.start_case(
            archive_no=ARCHIVE_NO, kind="reissue_21")
        case_no = started["case"]["case_no"]
        with pytest.raises(ArchiveError) as exc:
            archive_service.submit_application(
                case_no, "continue_original_temperature", actor="u_lin")
        assert exc.value.code == "ORIGINAL_TEMPERATURE_ELECTION_REQUIRED"

        app = archive_service.submit_application(
            case_no, "continue_original_temperature", actor="u_lin",
            election="continue_original")
        body = app["application"]
        assert body["election"] == "continue_original"
        assert body["temperature_c"] == 21.0
        assert body["reading_text"] == "21°C"
        assert body["payload"]["source"] == "archive_snapshot"
        # 案件上留下显式选择标记
        assert archive_service.get_case(case_no)["election"] == "continue_original"


class TestFullReissueSaga:
    """端到端叙述演练（服务层），每一步对应任务的一条要求。"""

    def test_full_story(self):
        svc = archive_service

        # —— 起点：原 21 度报告已正式签发，无补交 ——
        original = svc.get_report(ORIGINAL_REPORT)
        assert original["status"] == "已签发"
        assert original["temperature_basis"] == "21°C"
        assert original["supplements"] == []
        original_conclusion = original["conclusion"]

        # —— 同一发布中断后重试存档受理：只记一次已受理存档 ——
        arc_retry = svc.create_archive(
            bridge_ref=TARGET_BRIDGE, prediction_no="DAMA-XSG-01")
        assert arc_retry["replayed"] is True
        assert arc_retry["archive"]["archive_no"] == ARCHIVE_NO
        assert arc_retry["archive"]["accept_no"] == ARCHIVE_ACCEPT
        assert len(svc.list_archives()) == 1

        # —— 系统正常时取得可核验的补发受理号 ——
        started = svc.start_case(
            archive_no=ARCHIVE_NO, kind="reissue_21", initiator="u_lin")
        assert started["replayed"] is False
        case = started["case"]
        case_no, bf_no = case["case_no"], case["accept_no"]
        assert case_no == "FH-2026-0001"
        assert bf_no == "BF-2026-0001"
        acceptance = svc.verify_acceptance(bf_no)
        assert acceptance["verified"] is True
        assert acceptance["acceptance_type"] == "reissue_acceptance"
        # 重复发起同案幂等
        restart = svc.start_case(archive_no=ARCHIVE_NO, kind="reissue_21")
        assert restart["replayed"] is True
        assert restart["case"]["case_no"] == case_no
        # 面板：归档复核/预测审核/报告审批/监测复核；监测员本人不在面板
        panel_ids = {r["user_id"] for r in case["reviewers"]}
        assert panel_ids == {"u_lin", "u_zhang", "u_li", "u_zhao"}
        assert {r["user_id"] for r in case["remaining_reviewers"]} == panel_ids

        # —— 归档员显式选择继续原温度 ——
        svc.submit_application(
            case_no, "continue_original_temperature", actor="u_lin",
            election="continue_original")

        # —— 监测更正生效 18 度并核实 ——
        svc.correct_evidence(TEMP_NO, 18.0, actor="u_zhou",
                             reason="温度传感器标定修正", verifier="u_zhao")

        # —— 同一份补发复核收到已核实新证据 ——
        new_app = svc.submit_application(
            case_no, "new_evidence", actor="u_zhang", evidence_no=TEMP_NO,
            note="预测人补交18度版本")
        assert new_app["application"]["temperature_c"] == 18.0
        assert new_app["application"]["verified"] is True
        case_now = svc.get_case(case_no)
        assert {a["app_type"] for a in case_now["applications"]} == {
            "continue_original_temperature", "new_evidence"}
        conflict_types = {c["type"] for c in case_now["conflicts"]}
        assert "temperature_corrected_after_archive" in conflict_types
        assert "dual_evidence_positions_in_one_review" in conflict_types

        # —— 已发布与待审资格分别核对 ——
        eligibility = svc.eligibility(TARGET_BRIDGE)
        published_nos = [p["report_no"] for p in eligibility["published"]]
        assert published_nos == [ORIGINAL_REPORT]
        pub = eligibility["published"][0]
        assert pub["temperature_basis"] == "21°C" and pub["can_modify_original"] is False
        assert any(c["case_no"] == case_no
                   for c in eligibility["pending_review"]["cases"])

        # —— 原归档查询进入恢复、随后未恢复 ——
        svc.set_query_mode("recovering")
        recovering = svc.get_archive(ARCHIVE_NO)
        assert recovering["query_degraded"] is True
        svc.set_query_mode("down")
        with pytest.raises(ArchiveError) as down_exc:
            svc.get_archive(ARCHIVE_NO)
        assert down_exc.value.status == 503
        assert down_exc.value.code == "ARCHIVE_QUERY_UNAVAILABLE"
        # 受理号核验通道不受归档查询故障影响
        assert svc.verify_acceptance(bf_no)["verified"] is True

        # —— 用原受理实际复核并补交 21 度旧报告，当场取得有效回执 ——
        result = svc.review_case(
            accept_no=bf_no, reviewer_id="u_lin", decision="approve",
            usable_for_new_conclusion=True,
            note="归档查询未恢复，凭原受理当场办理")
        assert result["replayed"] is False
        receipt = result["review_result"]["receipt"]
        receipt_no = receipt["receipt_no"]
        supplement_no = receipt["supplement_no"]
        assert receipt_no == "HZ-2026-0001"
        assert supplement_no == "BJ-2026-0001"
        assert receipt["valid"] is True
        assert receipt["payload"]["temperature_basis_used"] == "21°C"
        assert receipt["payload"]["election"] == "continue_original"
        assert receipt["payload"]["usable_for_new_conclusion"] is True
        verified_receipt = svc.verify_receipt(receipt_no)
        assert verified_receipt["verified"] is True

        # 原 21 度签发未被改写，只多了一份补交
        after = svc.get_report(ORIGINAL_REPORT)
        assert after["status"] == "已签发"
        assert after["temperature_basis"] == "21°C"
        assert after["conclusion"] == original_conclusion
        assert len(after["supplements"]) == 1
        assert after["supplements"][0]["supplement_no"] == supplement_no

        counts = svc.get_system_state()["counts"]
        assert counts["supplements"] == 1
        assert counts["receipts"] == 1
        assert counts["cases"] == 1
        assert len(svc.list_reports()) == 1  # 尚未产生 18 度新结论

        # —— 断线后从原受理号重试：不新增补交 / 回执 / 发布 ——
        retry = svc.review_case(
            accept_no=bf_no, reviewer_id="u_lin", decision="approve")
        assert retry["replayed"] is True
        assert retry["review_result"]["receipt"]["receipt_no"] == receipt_no
        assert retry["review_result"]["supplement_no"] == supplement_no
        counts = svc.get_system_state()["counts"]
        assert counts["supplements"] == 1
        assert counts["receipts"] == 1
        assert counts["cases"] == 1
        assert len(svc.get_report(ORIGINAL_REPORT)["supplements"]) == 1
        assert len(svc.list_archives()) == 1

        # —— 再次进入补发复核：查清还有谁可以审核 ——
        reviewers = svc.list_reviewers(case_no)
        remaining = {r["user_id"] for r in reviewers["remaining_reviewers"]}
        assert remaining == {"u_zhang", "u_li", "u_zhao"}
        # 另一位审核人可追加会签，且不产生第二份回执/补交
        countersign = svc.review_case(
            case_no=case_no, reviewer_id="u_li", decision="approve",
            note="报告审批人会签")
        assert countersign["countersign"] is True
        remaining_after = {
            r["user_id"] for r in svc.list_reviewers(case_no)["remaining_reviewers"]}
        assert remaining_after == {"u_zhang", "u_zhao"}
        counts = svc.get_system_state()["counts"]
        assert counts["receipts"] == 1 and counts["supplements"] == 1

        # 无权审核人被拒绝
        with pytest.raises(ArchiveError) as forbidden:
            svc.review_case(case_no=case_no, reviewer_id="u_zhou",
                            decision="approve")
        assert forbidden.value.status == 403
        assert forbidden.value.code == "REVIEWER_NOT_ELIGIBLE"

        # —— 为 18 度发起独立新审核 ——
        svc.set_query_mode("normal")
        new_case = svc.start_case(
            kind="new_18", bridge_ref=TARGET_BRIDGE, initiator="u_zhang",
            idempotency_key="case:new18:xiangshangang:18")
        assert new_case["replayed"] is False
        c2 = new_case["case"]
        case2_no, bf2 = c2["case_no"], c2["accept_no"]
        assert case2_no == "FH-2026-0002" and bf2 == "BF-2026-0002"
        svc.submit_application(
            case2_no, "new_evidence", actor="u_zhang", evidence_no=TEMP_NO,
            note="18度更正材料独立送审")
        review2 = svc.review_case(
            case_no=case2_no, reviewer_id="u_li", decision="approve",
            usable_for_new_conclusion=True)
        r2out = review2["review_result"]
        new_report = r2out["new_conclusion"]
        token = r2out["reconfirmation"]["token"]
        assert new_report["report_no"] == "REPO-XSG-2026-002"
        assert new_report["status"] == "待签发"
        assert new_report["temperature_basis"] == "18°C"
        assert new_report["supersedes_report_no"] == ORIGINAL_REPORT

        # 新 18 度不能改原签发
        original_again = svc.get_report(ORIGINAL_REPORT)
        assert original_again["status"] == "已签发"
        assert original_again["temperature_basis"] == "21°C"
        assert original_again["conclusion"] == original_conclusion

        # —— 尚未签发的新结论有可追查的重新确认入口 ——
        entry = svc.get_reconfirmation(token)
        assert entry["status"] == "待重新确认"
        assert entry["conclusion_report_no"] == "REPO-XSG-2026-002"
        confirmed = svc.confirm_reconfirmation(
            token, actor="u_zhao", note="监测复核人重新确认18度读数")
        assert confirmed["reconfirmation"]["status"] == "已确认"
        assert len(confirmed["reconfirmation"]["trace"]) >= 1
        # 重新确认只留痕，不签发
        assert confirmed["conclusion_report"]["status"] == "待签发"
        assert confirmed["conclusion_report"]["issued"] is False

        # 重新确认入口可重复留痕且全程可追查（首条是建入口事件）
        svc.confirm_reconfirmation(token, actor="u_zhang", note="预测人再次确认")
        trace = svc.get_reconfirmation(token)["trace"]
        assert trace[0]["action"] == "new_review_approved"
        reconfirm_actions = [t for t in trace if t["action"] == "reconfirm"]
        assert [t["actor"] for t in reconfirm_actions] == ["u_zhao", "u_zhang"]

        # —— 资格终态核对 ——
        final_elig = svc.eligibility(TARGET_BRIDGE)
        assert [p["report_no"] for p in final_elig["published"]] == [ORIGINAL_REPORT]
        pending_concl = final_elig["pending_review"]["conclusions"]
        assert len(pending_concl) == 1
        assert pending_concl[0]["report_no"] == "REPO-XSG-2026-002"

        # —— 旧存档始终是存档，没有变成新发布 ——
        archives = svc.list_archives()
        assert all(a["status"] == "已受理" for a in archives)
        reports = svc.list_reports()
        report_nos = {r["report_no"] for r in reports}
        assert "ARCH-2026-0001" not in report_nos
        assert report_nos == {ORIGINAL_REPORT, "REPO-XSG-2026-002"}
        # 事件流记录了完整链路
        event_kinds = {e["kind"] for e in svc.list_events(limit=500)}
        for kind in (
            "archive_accepted", "archive_retry_replayed", "case_opened",
            "application_submitted", "temperature_corrected",
            "receipt_issued", "supplement_issued", "review_countersigned",
            "new_conclusion_created", "reconfirm_entry_created",
            "reconfirmation_confirmed",
        ):
            assert kind in event_kinds, f"缺少事件 {kind}"


class TestHttpLayerAndRegistry:
    def test_router_endpoints_work_directly_and_map_errors(self):
        body = ArchiveCreateBody(
            bridge_ref=TARGET_BRIDGE, prediction_no="DAMA-XSG-01",
            idempotency_key="http-direct-1")
        resp = http_create_archive(body)
        assert resp["ok"] is True
        assert resp["archive"]["archive_no"] == ARCHIVE_NO  # 自然键命中种子

        # 幂等受理号复核通道（HTTP 函数直调）：先建 21 度补发案件并做显式选择
        started = archive_service.start_case(
            archive_no=ARCHIVE_NO, kind="reissue_21")
        bf = started["case"]["accept_no"]
        archive_service.submit_application(
            started["case"]["case_no"], "continue_original_temperature",
            election="continue_original")
        http_resp = http_review_by_acceptance(
            bf, ReviewBody(reviewer_id="u_lin", decision="approve"))
        assert http_resp["ok"] is True
        assert http_resp["review_result"]["receipt"]["receipt_no"] == "HZ-2026-0001"

        # 错误映射为 HTTPException
        from app.routers.archive import get_archive as http_get_archive
        archive_service.set_query_mode("down")
        with pytest.raises(HTTPException) as exc:
            http_get_archive(ARCHIVE_NO)
        assert exc.value.status_code == 503
        assert exc.value.detail["code"] == "ARCHIVE_QUERY_UNAVAILABLE"

    def test_services_registered_without_changing_20_modules(self):
        assert len(store.module_names()) == 20
        assert service_for("release_archive") is archive_service
        review_svc = service_for("reissue_review")
        assert isinstance(review_svc, ReissueReviewService)
        items, total = review_svc.list_entries(page=1, size=20)
        assert total == 0 or all("case_no" in i for i in items)
        arc_items, arc_total = archive_service.list_entries(page=1, size=20)
        assert arc_total == 1
        assert arc_items[0]["archive_no"] == ARCHIVE_NO

    def test_generic_action_path_for_archive_retry(self):
        item = archive_service.get_entry(1)
        assert item is not None and item["archive_no"] == ARCHIVE_NO
        entry, msg = archive_service.run_action(1, "幂等重试")
        assert entry is not None
        assert entry["archive_no"] == ARCHIVE_NO
        assert "一次" in msg or "唯一" in msg

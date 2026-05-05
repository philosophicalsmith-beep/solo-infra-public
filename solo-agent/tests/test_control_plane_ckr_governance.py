from __future__ import annotations

from solo_agent.control_plane.server import create_control_plane_server


class FakeFastMCP:
    def __init__(self, name, instructions=None, **kwargs):
        self.name = name
        self.instructions = instructions
        self.kwargs = kwargs
        self.tools: dict[str, dict] = {}

    def tool(self, name: str, description: str):
        def decorator(func):
            self.tools[name] = {"description": description, "func": func}
            return func

        return decorator


def test_control_plane_ckr_governance_tools_execute_via_handlers():
    captured: dict[str, object] = {}

    def _merge_check_handler(db_path, limit=8, lookback_days=10):
        captured["merge_check"] = {"db_path": db_path, "limit": limit, "lookback_days": lookback_days}
        return {
            "status": "ok",
            "generated_at": "2026-04-20T00:00:00+00:00",
            "summary": {"candidate_pair_count": 1, "suggestion_count": 1},
            "items": [],
        }

    def _preview_handler(db_path, decisions):
        captured["preview"] = {"db_path": db_path, "decisions": decisions}
        return {
            "status": "ok",
            "mode": "preview",
            "summary": {"decision_count": len(decisions), "ready_count": len(decisions), "blocked_count": 0},
            "items": [{"status": "ready"} for _ in decisions],
        }

    def _approved_handler(db_path, request_id, reviewed_by, reason, decisions):
        captured["approved"] = {
            "db_path": db_path,
            "request_id": request_id,
            "reviewed_by": reviewed_by,
            "reason": reason,
            "decisions": decisions,
        }
        return {
            "status": "ok",
            "mode": "execute",
            "receipt": {"request_id": request_id},
            "summary": {"success_count": len(decisions), "failed_count": 0},
            "items": [{"status": "applied"} for _ in decisions],
        }

    def _receipt_handler(db_path, request_id="", limit=20):
        captured["receipt"] = {"db_path": db_path, "request_id": request_id, "limit": limit}
        return {"status": "ok", "count": 1, "items": [{"request_id": request_id or "kgov-001"}]}

    def _merge_apply_handler(db_path, source_id, target_id, merged_by, merge_note=""):
        captured["merge_apply"] = {
            "db_path": db_path,
            "source_id": source_id,
            "target_id": target_id,
            "merged_by": merged_by,
            "merge_note": merge_note,
        }
        return {
            "status": "ok",
            "merged_at": "2026-04-20T00:00:00+00:00",
            "source_id": source_id,
            "target_id": target_id,
            "target": {"id": target_id},
        }

    server = create_control_plane_server(
        fact_db_path="/tmp/fact.db",
        fastmcp_cls=FakeFastMCP,
        trace_lister=lambda fact_db_path, limit=10: [],
        snapshot_backlog_handler=lambda fact_db_path, since_hours=48, limit=10: {"status": "ok", "articles": []},
        audit_handler=lambda fact_db_path, run_id=None, limit=10: {"status": "ok", "runs": []},
        runtime_config={"knowledge_base": {"db_path": "/tmp/knowledge.db"}},
        cockpit_name="claude_code",
        capability_profile="diagnostic_operator",
        principal_id="tester",
        ckr_merge_health_check_handler=_merge_check_handler,
        preview_knowledge_governance_decisions_handler=_preview_handler,
        execute_approved_knowledge_governance_decisions_handler=_approved_handler,
        inspect_knowledge_governance_receipts_handler=_receipt_handler,
    )

    merge_check = server.tools["ckr_merge_health_check"]["func"](limit=6, lookback_days=9)
    preview = server.tools["preview_knowledge_governance_decisions"]["func"](
        decisions=[{"knowledge_id": "claim-1", "decision": "promote", "review_note": "通过"}]
    )
    approved = server.tools["execute_approved_knowledge_governance_decisions"]["func"](
        request_id="kgov-001",
        reason="nightly governance",
        decisions=[{"knowledge_id": "claim-1", "decision": "promote", "review_note": "通过"}],
    )
    server.tools["execute_approved_knowledge_governance_decisions"]["func"](
        request_id="kgov-002",
        reviewed_by="explicit-operator",
        reason="explicit governance",
        decisions=[{"knowledge_id": "claim-2", "decision": "reject", "review_note": "不通过"}],
    )
    receipts = server.tools["inspect_knowledge_governance_receipts"]["func"](request_id="kgov-001")

    assert captured["merge_check"] == {"db_path": "/tmp/knowledge.db", "limit": 6, "lookback_days": 9}
    assert captured["preview"] == {
        "db_path": "/tmp/knowledge.db",
        "decisions": [{"knowledge_id": "claim-1", "decision": "promote", "review_note": "通过"}],
    }
    assert captured["approved"] == {
        "db_path": "/tmp/knowledge.db",
        "request_id": "kgov-002",
        "reviewed_by": "explicit-operator",
        "reason": "explicit governance",
        "decisions": [{"knowledge_id": "claim-2", "decision": "reject", "review_note": "不通过"}],
    }
    assert captured["receipt"] == {
        "db_path": "/tmp/knowledge.db",
        "request_id": "kgov-001",
        "limit": 20,
    }
    assert merge_check["operator_surface"]["tool_name"] == "ckr_merge_health_check"
    assert merge_check["operator_surface"]["tool_access"] == "controlled_dry_run"
    assert merge_check["operator_surface"]["contract_name"] == "ckr_merge_health_check_v1"
    assert preview["operator_surface"]["tool_name"] == "preview_knowledge_governance_decisions"
    assert preview["operator_surface"]["tool_access"] == "preview_only"
    assert preview["operator_surface"]["contract_name"] == "preview_knowledge_governance_decisions_v1"
    assert approved["operator_surface"]["tool_name"] == "execute_approved_knowledge_governance_decisions"
    assert approved["operator_surface"]["tool_access"] == "approval_gated_write"
    assert approved["operator_surface"]["contract_name"] == "execute_approved_knowledge_governance_decisions_v1"
    assert receipts["operator_surface"]["tool_name"] == "inspect_knowledge_governance_receipts"
    assert receipts["operator_surface"]["tool_access"] == "read_only"
    assert receipts["operator_surface"]["contract_name"] == "inspect_knowledge_governance_receipts_v1"
    assert "apply_knowledge_governance_decisions" not in server.tools
    assert "apply_ckr_merge" not in server.tools

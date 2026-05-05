"""Heart Health Gate Contract 测试。

验证 gate_contract 模块的 verdict 构建和验证函数：
1. build_health_verdict 总是返回完整字段集
2. build_gate_verdict 的 overall_status 由 health + smoke 组合逻辑决定
3. build_operator_verdict 的 recommended_action 由 gate 判定决策驱动
4. validate_* 函数能捕获缺少字段、错误类型、非法枚举值
5. 枚举集合不允许漂移
"""

from services.heart.gate_contract import (
    ALERT_CODES,
    CADENCE_REQUIRED_FIELDS,
    DEFAULT_CADENCE_CONFIG,
    GATE_OVERALL_STATUSES,
    HEALTH_STATUSES,
    HEALTH_OVERVIEW_FIELDS,
    RECOMMENDED_ACTIONS,
    SESSION_REPORT_HANDOFF_FIELDS,
    TRIGGER_REQUIRED_FIELDS,
    WAKE_REQUIRED_FIELDS,
    build_cadence_config,
    build_error_summary,
    build_gate_verdict,
    build_health_verdict,
    build_health_overview,
    build_health_check_launcher_inputs,
    build_operator_gate_chain_bundle,
    build_notify_session_report,
    build_health_session_failure_report,
    build_health_session_report,
    build_operator_trigger_payload,
    build_operator_verdict,
    build_trigger_info,
    build_wake_payload,
    default_cadence_config,
    extract_session_report_handoff,
    merge_session_error_surface,
    resolve_cadence_config,
    validate_cadence_config,
    validate_gate_verdict,
    validate_health_verdict,
    validate_health_overview,
    validate_health_session_report,
    validate_operator_verdict,
    validate_operator_trigger_payload,
    validate_wake_payload,
    render_alert_message,
    render_health_session_report,
    render_notify_operator_message,
    render_operator_verdict_report,
)


# ── 枚举完整性 ────────────────────────────────────────────────


def test_health_statuses_is_frozen_and_complete():
    """健康状态枚举必须包含且仅包含这三个值。"""
    assert HEALTH_STATUSES == frozenset({"healthy", "alert", "unknown"})


def test_gate_overall_statuses_is_frozen_and_complete():
    """gate 总体状态枚举必须包含且仅包含这三个值。"""
    assert GATE_OVERALL_STATUSES == frozenset({"passed", "attention", "failed"})


def test_alert_codes_is_frozen_and_complete():
    """alert code 枚举必须包含所有已知告警类型。"""
    assert "trace_db_missing" in ALERT_CODES
    assert "trace_db_invalid" in ALERT_CODES
    assert "trace_recent_failures" in ALERT_CODES
    assert len(ALERT_CODES) == 3


def test_recommended_actions_is_frozen_and_complete():
    """推荐动作枚举必须包含所有已知动作。"""
    assert "metadata_gate_passed" in RECOMMENDED_ACTIONS
    assert "operator_gate_passed" in RECOMMENDED_ACTIONS
    assert "review_controlled_dry_run" in RECOMMENDED_ACTIONS
    assert "inspect_trace_health" in RECOMMENDED_ACTIONS
    assert "inspect_failed_checks" in RECOMMENDED_ACTIONS
    assert len(RECOMMENDED_ACTIONS) == 5


# ── build_health_verdict ─────────────────────────────────────


def test_build_health_verdict_returns_complete_fields():
    """构建的 health verdict 必须包含所有 contract 字段。"""
    verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="healthy",
        alerts=[],
        max_gap_hours=28,
        gap_hours=4.5,
        latest_success_run={"run_id": "run-1", "triggered_at": "2026-04-03T05:00:00+08:00"},
        recent_daily_runs=[{"run_id": "run-1"}],
        recent_failure_count=0,
        recent_success_count=1,
    )

    # 所有必填字段都在
    assert "checked_at" in verdict
    assert "status" in verdict
    assert "alerts" in verdict
    assert "max_gap_hours" in verdict
    assert "gap_hours" in verdict
    assert "latest_success_run" in verdict
    assert "recent_daily_runs" in verdict
    assert "recent_failure_count" in verdict
    assert "recent_success_count" in verdict

    # 值正确
    assert verdict["status"] == "healthy"
    assert verdict["alerts"] == []
    assert verdict["gap_hours"] == 4.5
    assert verdict["recent_failure_count"] == 0
    assert verdict["recent_success_count"] == 1


def test_build_health_verdict_normalizes_unknown_status():
    """非法 status 被归一化为 unknown。"""
    verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="invalid_status",
        alerts=[],
        max_gap_hours=28,
        gap_hours=None,
        latest_success_run=None,
        recent_daily_runs=[],
        recent_failure_count=0,
        recent_success_count=0,
    )
    assert verdict["status"] == "unknown"


def test_build_health_verdict_handles_alert_state():
    """告警状态下的 health verdict 字段正确。"""
    verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="alert",
        alerts=["trace_recent_failures"],
        max_gap_hours=28,
        gap_hours=40.0,
        latest_success_run={"run_id": "run-old"},
        recent_daily_runs=[{"run_id": "run-f1"}, {"run_id": "run-f2"}, {"run_id": "run-f3"}],
        recent_failure_count=3,
        recent_success_count=0,
    )

    assert verdict["status"] == "alert"
    assert len(verdict["alerts"]) == 1
    assert verdict["gap_hours"] == 40.0
    assert verdict["recent_failure_count"] == 3


def test_build_health_verdict_allows_none_gap_hours():
    """gap_hours 为 None 时表示没有成功记录。"""
    verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="alert",
        alerts=["trace_db_missing"],
        max_gap_hours=28,
        gap_hours=None,
        latest_success_run=None,
        recent_daily_runs=[],
        recent_failure_count=0,
        recent_success_count=0,
    )
    assert verdict["gap_hours"] is None
    assert verdict["latest_success_run"] is None


# ── build_gate_verdict ───────────────────────────────────────


def test_build_gate_verdict_passed_when_all_healthy():
    """health healthy + smoke passed → overall passed。"""
    verdict = build_gate_verdict(
        health_status="healthy",
        health_alerts=[],
        smoke_status="passed",
        smoke_recommended_action="",
        failed_tools=[],
    )

    assert verdict["overall_status"] == "passed"
    assert verdict["health_status"] == "healthy"
    assert verdict["smoke_status"] == "passed"
    assert verdict["failed_tools"] == []


def test_build_gate_verdict_failed_when_smoke_not_passed():
    """smoke 不通过 → overall failed。"""
    verdict = build_gate_verdict(
        health_status="healthy",
        health_alerts=[],
        smoke_status="failed",
        smoke_recommended_action="",
        failed_tools=["tool_a", "tool_b"],
    )

    assert verdict["overall_status"] == "failed"
    assert verdict["failed_tools"] == ["tool_a", "tool_b"]


def test_build_gate_verdict_attention_when_health_alert():
    """health 告警 + smoke passed → overall attention。"""
    verdict = build_gate_verdict(
        health_status="alert",
        health_alerts=["trace_recent_failures"],
        smoke_status="passed",
        smoke_recommended_action="",
        failed_tools=[],
    )

    assert verdict["overall_status"] == "attention"
    assert verdict["health_alerts"] == ["trace_recent_failures"]


def test_build_gate_verdict_attention_when_dry_run_needs_review():
    """controlled dry run 需要审查 → overall attention。"""
    verdict = build_gate_verdict(
        health_status="healthy",
        health_alerts=[],
        smoke_status="passed",
        smoke_recommended_action="controlled_dry_run_needs_review",
        failed_tools=[],
    )

    assert verdict["overall_status"] == "attention"


def test_build_gate_verdict_smoke_failure_overrides_health_alert():
    """smoke 失败优先于 health 告警（failed > attention）。"""
    verdict = build_gate_verdict(
        health_status="alert",
        health_alerts=["trace_recent_failures"],
        smoke_status="failed",
        smoke_recommended_action="",
        failed_tools=["tool_x"],
    )

    assert verdict["overall_status"] == "failed"


# ── build_operator_verdict ───────────────────────────────────


def test_build_operator_verdict_metadata_gate_passed():
    """metadata-only profile 通过时的 operator verdict。"""
    verdict = build_operator_verdict(
        gate_summary={
            "overall_status": "passed",
            "health_status": "healthy",
            "health_alerts": [],
            "smoke_recommended_action": "",
            "failed_tools": [],
        },
        health_overview={
            "latest_success_run_id": "run-1",
            "gap_hours": 4.5,
        },
        smoke_payload={
            "profile": "metadata-only",
            "operator_summary": {},
        },
        report_path=None,
    )

    assert verdict["recommended_action"] == "metadata_gate_passed"
    assert verdict["overall_status"] == "passed"
    assert verdict["profile"] == "metadata-only"
    assert verdict["latest_success_run_id"] == "run-1"
    assert verdict["gap_hours"] == 4.5


def test_build_operator_verdict_inspect_failed_checks():
    """gate failed 时推荐 inspect_failed_checks。"""
    verdict = build_operator_verdict(
        gate_summary={
            "overall_status": "failed",
            "health_status": "healthy",
            "health_alerts": [],
            "smoke_recommended_action": "",
            "failed_tools": ["tool_x"],
        },
        health_overview={"latest_success_run_id": "", "gap_hours": None},
        smoke_payload={"profile": "metadata-only", "operator_summary": {}},
        report_path=None,
    )

    assert verdict["recommended_action"] == "inspect_failed_checks"


def test_build_operator_verdict_inspect_trace_health():
    """health alert 时推荐 inspect_trace_health。"""
    verdict = build_operator_verdict(
        gate_summary={
            "overall_status": "attention",
            "health_status": "alert",
            "health_alerts": ["trace_recent_failures"],
            "smoke_recommended_action": "",
            "failed_tools": [],
        },
        health_overview={"latest_success_run_id": "run-old", "gap_hours": 40.0},
        smoke_payload={"profile": "metadata-only", "operator_summary": {}},
        report_path=None,
    )

    assert verdict["recommended_action"] == "inspect_trace_health"


def test_build_operator_verdict_review_controlled_dry_run():
    """dry run 需要审查时推荐 review_controlled_dry_run。"""
    verdict = build_operator_verdict(
        gate_summary={
            "overall_status": "attention",
            "health_status": "healthy",
            "health_alerts": [],
            "smoke_recommended_action": "controlled_dry_run_needs_review",
            "failed_tools": [],
        },
        health_overview={"latest_success_run_id": "run-1", "gap_hours": 4.0},
        smoke_payload={
            "profile": "daily-serial-dry-run",
            "operator_summary": {
                "dry_run_outcome_class": "needs_review",
                "run_id": "run-dry-1",
                "trace_status": "completed",
                "stop_reason": "tool_calls_exhausted",
            },
        },
        report_path="/tmp/gate-report.json",
    )

    assert verdict["recommended_action"] == "review_controlled_dry_run"
    assert verdict["dry_run_outcome_class"] == "needs_review"
    assert verdict["run_id"] == "run-dry-1"
    assert verdict["report_path"] == "/tmp/gate-report.json"


def test_build_operator_verdict_operator_gate_passed():
    """dry run 完成时推荐 operator_gate_passed。"""
    verdict = build_operator_verdict(
        gate_summary={
            "overall_status": "passed",
            "health_status": "healthy",
            "health_alerts": [],
            "smoke_recommended_action": "controlled_dry_run_completed",
            "failed_tools": [],
        },
        health_overview={"latest_success_run_id": "run-1", "gap_hours": 4.0},
        smoke_payload={"profile": "daily-serial-dry-run", "operator_summary": {}},
        report_path=None,
    )

    assert verdict["recommended_action"] == "operator_gate_passed"


def test_build_health_overview_extracts_health_summary_fields():
    """health_overview 应由统一 contract 负责抽取。"""
    overview = build_health_overview(
        {
            "status": "alert",
            "alerts": ["trace_recent_failures"],
            "gap_hours": 40.0,
            "latest_success_run": {
                "run_id": "run-old",
                "triggered_at": "2026-04-01T05:00:00+08:00",
            },
            "recent_failure_count": 3,
            "recent_success_count": 0,
        }
    )

    assert overview == {
        "status": "alert",
        "alerts": ["trace_recent_failures"],
        "gap_hours": 40.0,
        "latest_success_run_id": "run-old",
        "latest_success_triggered_at": "2026-04-01T05:00:00+08:00",
        "recent_failure_count": 3,
        "recent_success_count": 0,
    }
    assert set(overview.keys()) == HEALTH_OVERVIEW_FIELDS


# ── validate_health_verdict ──────────────────────────────────


def test_validate_health_verdict_passes_on_complete_payload():
    """完整正确的 payload 应该验证通过（0 errors）。"""
    verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="healthy",
        alerts=[],
        max_gap_hours=28,
        gap_hours=4.5,
        latest_success_run={"run_id": "run-1"},
        recent_daily_runs=[{"run_id": "run-1"}],
        recent_failure_count=0,
        recent_success_count=1,
    )
    errors = validate_health_verdict(verdict)
    assert errors == []


def test_validate_health_verdict_catches_missing_fields():
    """缺少必填字段应该被捕获。"""
    errors = validate_health_verdict({"status": "healthy"})
    missing = [e for e in errors if "缺少" in e]
    assert len(missing) >= 5  # 至少缺了 checked_at, alerts, max_gap_hours, 等


def test_validate_health_verdict_catches_wrong_type():
    """字段类型错误应该被捕获。"""
    errors = validate_health_verdict({
        "checked_at": "2026-04-03T09:00:00",
        "status": "healthy",
        "alerts": "not_a_list",  # 应该是 list
        "max_gap_hours": 28,
        "gap_hours": 4.5,
        "latest_success_run": None,
        "recent_daily_runs": [],
        "recent_failure_count": 0,
        "recent_success_count": 0,
    })
    type_errors = [e for e in errors if "类型错误" in e]
    assert len(type_errors) >= 1


def test_validate_health_verdict_catches_illegal_status():
    """非法 status 值应该被标记。"""
    errors = validate_health_verdict({
        "checked_at": "2026-04-03T09:00:00",
        "status": "broken",  # 不在枚举里
        "alerts": [],
        "max_gap_hours": 28,
        "gap_hours": None,
        "latest_success_run": None,
        "recent_daily_runs": [],
        "recent_failure_count": 0,
        "recent_success_count": 0,
    })
    status_errors = [e for e in errors if "非法 status" in e]
    assert len(status_errors) == 1


# ── validate_gate_verdict ────────────────────────────────────


def test_validate_gate_verdict_passes_on_complete_payload():
    """完整正确的 gate verdict 应该验证通过。"""
    verdict = build_gate_verdict(
        health_status="healthy",
        health_alerts=[],
        smoke_status="passed",
        smoke_recommended_action="",
        failed_tools=[],
    )
    errors = validate_gate_verdict(verdict)
    assert errors == []


def test_validate_gate_verdict_catches_missing_fields():
    """缺少字段应该被捕获。"""
    errors = validate_gate_verdict({"overall_status": "passed"})
    assert len(errors) >= 3


def test_validate_gate_verdict_catches_illegal_overall_status():
    """非法 overall_status 应该被标记。"""
    errors = validate_gate_verdict({
        "overall_status": "unknown",  # 不在 gate 枚举里
        "health_status": "healthy",
        "health_alerts": [],
        "smoke_status": "passed",
        "smoke_recommended_action": "",
        "failed_tools": [],
    })
    status_errors = [e for e in errors if "非法 overall_status" in e]
    assert len(status_errors) == 1


def test_validate_gate_verdict_rejects_non_dict():
    """非 dict 输入应该直接拒绝。"""
    errors = validate_gate_verdict("not a dict")
    assert errors == ["payload 必须是 dict"]


def test_validate_health_verdict_rejects_non_dict():
    """非 dict 输入应该直接拒绝。"""
    errors = validate_health_verdict([1, 2, 3])
    assert errors == ["payload 必须是 dict"]


def test_validate_health_overview_catches_missing_fields():
    """health_overview 缺字段时必须报错。"""
    errors = validate_health_overview({"status": "healthy"})
    assert any("latest_success_run_id" in error for error in errors)
    assert any("recent_failure_count" in error for error in errors)


def test_validate_operator_verdict_catches_missing_fields():
    """operator verdict 必须有稳定字段集合。"""
    errors = validate_operator_verdict({"overall_status": "passed"})
    assert any("recommended_action" in error for error in errors)
    assert any("profile" in error for error in errors)

# ── render_alert_message ─────────────────────────────────────


def test_render_alert_message_formats_alert_correctly():
    """告警消息应该包含所有关键字段。"""
    health_verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="alert",
        alerts=["trace_recent_failures"],
        max_gap_hours=28,
        gap_hours=40.0,
        latest_success_run={"run_id": "run-old", "triggered_at": "2026-04-01T05:00:00+08:00"},
        recent_daily_runs=[{"run_id": "run-f1"}, {"run_id": "run-f2"}, {"run_id": "run-f3"}],
        recent_failure_count=3,
        recent_success_count=0,
    )
    message = render_alert_message(health_verdict)

    assert "[生产告警] runtime trace 健康检查未通过" in message
    assert "alerts: trace_recent_failures" in message
    assert "latest_success_run: run-old" in message
    assert "gap_hours: 40.0h" in message
    assert "recent_failure_count: 3" in message
    assert "recent_success_count: 0" in message


def test_render_alert_message_handles_none_gap_hours():
    """当 gap_hours 为 None 时应该显示 unknown。"""
    health_verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="alert",
        alerts=["trace_db_missing"],
        max_gap_hours=28,
        gap_hours=None,
        latest_success_run=None,
        recent_daily_runs=[],
        recent_failure_count=0,
        recent_success_count=0,
    )
    message = render_alert_message(health_verdict)

    assert "gap_hours: unknown" in message
    assert "latest_success_run: <none>" in message


def test_render_alert_message_fallback_on_invalid_payload():
    """当 payload 验证失败时返回通用告警。"""
    # 故意传入缺少必填字段的 payload
    invalid_payload = {"status": "alert"}  # 缺少其他必填字段
    message = render_alert_message(invalid_payload)

    assert message == "[生产告警] 健康检查数据异常，请查看日志"


def test_render_alert_message_uses_contract_validation():
    """render_alert_message 应该使用 contract 的验证函数。"""
    from services.heart.gate_contract import validate_health_verdict

    # 构建一个有效的 verdict
    valid_verdict = build_health_verdict(
        checked_at="2026-04-03T09:00:00+08:00",
        status="healthy",
        alerts=[],
        max_gap_hours=28,
        gap_hours=4.5,
        latest_success_run=None,
        recent_daily_runs=[],
        recent_failure_count=0,
        recent_success_count=0,
    )
    
    # 验证应该通过
    assert validate_health_verdict(valid_verdict) == []
    
    # 渲染应该成功（不会返回 fallback 消息）
    message = render_alert_message(valid_verdict)
    assert "[生产告警] 健康检查数据异常" not in message


# ── Health Session Report Contract ───────────────────────────


def test_build_health_session_report_returns_complete_fields():
    """session report 必须统一暴露最终摘要字段。"""
    report = build_health_session_report(
        checked_at="2026-04-03T09:00:00+08:00",
        status="healthy",
        alerts=[],
        max_gap_hours=28,
        gap_hours=2.5,
        latest_success_run={"run_id": "run-1"},
        recent_daily_runs=[{"run_id": "run-1"}],
        recent_failure_count=0,
        recent_success_count=1,
        trigger_info=build_trigger_info(
            triggered_at="2026-04-03T09:00:00+08:00",
            trigger_source="cron",
            trigger_profile="health-check",
        ),
        notified=False,
        error_summary=build_error_summary(),
    )

    assert report["status"] == "healthy"
    assert report["alerts"] == []
    assert report["trigger_info"]["trigger_source"] == "cron"
    assert report["notified"] is False
    assert report["error_summary"]["severity"] == "none"
    assert validate_health_session_report(report) == []


def test_validate_health_session_report_catches_invalid_nested_fields():
    """session report 的 nested contract 也必须被校验。"""
    errors = validate_health_session_report(
        {
            "checked_at": "2026-04-03T09:00:00+08:00",
            "status": "healthy",
            "alerts": [],
            "max_gap_hours": 28,
            "gap_hours": None,
            "latest_success_run": None,
            "recent_daily_runs": [],
            "recent_failure_count": 0,
            "recent_success_count": 0,
            "trigger_info": "broken",
            "notified": "no",
            "error_summary": [],
        }
    )

    assert any("trigger_info" in error for error in errors)
    assert any("notified" in error for error in errors)
    assert any("error_summary" in error for error in errors)


def test_render_health_session_report_formats_final_summary():
    """统一 session report 渲染应覆盖状态、触发来源、通知与错误摘要。"""
    report = build_health_session_report(
        checked_at="2026-04-03T09:00:00+08:00",
        status="alert",
        alerts=["trace_recent_failures"],
        max_gap_hours=28,
        gap_hours=40.0,
        latest_success_run={"run_id": "run-old"},
        recent_daily_runs=[{"run_id": "run-old"}],
        recent_failure_count=1,
        recent_success_count=0,
        trigger_info=build_trigger_info(
            triggered_at="2026-04-03T09:00:00+08:00",
            trigger_source="cron",
            trigger_profile="health-check",
        ),
        notified=True,
        error_summary=build_error_summary(
            severity="warning",
            stage="notify",
            messages=["Telegram 配置不完整，跳过发送"],
        ),
    )

    summary = render_health_session_report(report)

    assert "[健康检查] 最终状态: alert" in summary
    assert "[健康检查] alerts: trace_recent_failures" in summary
    assert "[健康检查] 触发来源: cron" in summary
    assert "[健康检查] 已发送告警: yes" in summary
    assert "notify" in summary


def test_build_notify_session_report_owns_notify_result_schema():
    """notify 最终结果必须由 contract 从 heartbeat report 派生，而不是调用方手拼。"""
    report = build_notify_session_report(
        heartbeat_report={
            "checked_at": "2026-04-03T09:00:00+08:00",
            "status": "alert",
            "alerts": ["trace_recent_failures"],
            "max_gap_hours": 28,
            "gap_hours": 40.0,
            "latest_success_run": {"run_id": "run-old"},
            "recent_daily_runs": [{"run_id": "run-old"}],
            "recent_failure_count": 1,
            "recent_success_count": 0,
        },
        trigger_info=build_trigger_info(
            triggered_at="2026-04-03T09:00:00+08:00",
            trigger_source="cron",
            trigger_profile="health-check",
        ),
        notified=True,
        error_summary=build_error_summary(
            severity="warning",
            stage="notify",
            messages=["Telegram cooldown"],
        ),
    )

    assert report["session_contract"] == "heart_health_session_report_v1"
    assert report["status"] == "alert"
    assert report["trigger_info"]["trigger_source"] == "cron"
    assert report["notified"] is True
    assert report["error_summary"]["stage"] == "notify"


def test_render_notify_operator_message_consumes_session_report_contract():
    """operator-facing alert message 应只消费 session report contract。"""
    report = build_health_session_report(
        checked_at="2026-04-03T09:00:00+08:00",
        status="alert",
        alerts=["trace_recent_failures"],
        max_gap_hours=28,
        gap_hours=40.0,
        latest_success_run={"run_id": "run-old", "triggered_at": "2026-04-01T05:00:00+08:00"},
        recent_daily_runs=[{"run_id": "run-old"}],
        recent_failure_count=1,
        recent_success_count=0,
        trigger_info=build_trigger_info(
            triggered_at="2026-04-03T09:00:00+08:00",
            trigger_source="cron",
            trigger_profile="health-check",
        ),
        notified=False,
        error_summary=build_error_summary(),
    )

    message = render_notify_operator_message(report)

    assert "[生产告警] runtime trace 健康检查未通过" in message
    assert "trace_recent_failures" in message
    assert "run-old" in message


def test_build_health_session_failure_report_owns_shell_failure_schema():
    """shell 失败路径也必须走统一 failure report builder，不能本地平铺 dict。"""
    report = build_health_session_failure_report(
        checked_at="2026-04-03T09:00:00+08:00",
        stage="shell_runner",
        message="boom",
        trigger_source="shell_runner",
        trigger_profile="health-check",
    )

    assert report["session_contract"] == "heart_health_session_report_v1"
    assert report["status"] == "unknown"
    assert report["trigger_info"]["trigger_source"] == "shell_runner"
    assert report["error_summary"] == {
        "severity": "error",
        "stage": "shell_runner",
        "messages": ["boom"],
    }


def test_render_operator_verdict_report_formats_operator_summary():
    """operator-facing report message 也必须由 contract 渲染。"""
    verdict = build_operator_verdict(
        gate_summary={
            "overall_status": "attention",
            "health_status": "alert",
            "health_alerts": ["trace_recent_failures"],
            "smoke_recommended_action": "",
            "failed_tools": [],
        },
        health_overview={
            "status": "alert",
            "alerts": ["trace_recent_failures"],
            "gap_hours": 40.0,
            "latest_success_run_id": "run-old",
            "latest_success_triggered_at": "2026-04-01T05:00:00+08:00",
            "recent_failure_count": 3,
            "recent_success_count": 0,
        },
        smoke_payload={"profile": "metadata-only", "operator_summary": {}},
        report_path="/tmp/gate-report.json",
    )

    message = render_operator_verdict_report(verdict)

    assert "[Heart Gate] overall_status: attention" in message
    assert "[Heart Gate] recommended_action: inspect_trace_health" in message
    assert "[Heart Gate] profile: metadata-only" in message
    assert "[Heart Gate] report_path: /tmp/gate-report.json" in message

# ── Heart Trigger Contract Tests ─────────────────────────────


# Wake Payload Tests

def test_build_wake_payload_returns_complete_fields():
    """构建的 wake payload 必须包含所有 contract 字段。"""
    payload = build_wake_payload(
        wake_at="2026-04-03T06:45:00+08:00",
        wake_source="cron",
        wake_profile="daily-briefing",
        wake_reason="scheduled run",
        wake_priority="normal",
        wake_context={"batch_id": "batch-001"},
    )
    
    for field in WAKE_REQUIRED_FIELDS:
        assert field in payload
    assert payload["wake_source"] == "cron"
    assert payload["wake_profile"] == "daily-briefing"
    assert payload["wake_context"]["batch_id"] == "batch-001"


def test_build_wake_payload_normalizes_invalid_enum():
    """非法枚举值应该被归一化为默认值。"""
    payload = build_wake_payload(
        wake_at="2026-04-03T06:45:00+08:00",
        wake_source="invalid_source",
        wake_profile="daily-briefing",
        wake_priority="invalid_priority",
    )
    assert payload["wake_source"] == "operator"  # default fallback
    assert payload["wake_priority"] == "normal"  # default fallback


def test_validate_wake_payload_catches_missing_fields():
    """缺少必填字段应该被捕获。"""
    errors = validate_wake_payload({"wake_at": "2026-04-03T06:45:00+08:00"})
    missing = [e for e in errors if "缺少必填字段" in e]
    assert len(missing) >= 2  # 至少缺 wake_source 和 wake_profile


def test_validate_wake_payload_catches_illegal_enum():
    """非法枚举值应该被标记。"""
    errors = validate_wake_payload({
        "wake_at": "2026-04-03T06:45:00+08:00",
        "wake_source": "broken",
        "wake_profile": "daily-briefing",
    })
    enum_errors = [e for e in errors if "非法 wake_source" in e]
    assert len(enum_errors) == 1


# Cadence Config Tests

def test_build_cadence_config_returns_complete_fields():
    """构建的 cadence config 必须包含所有 contract 字段。"""
    config = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
        grace_period_min=10,
        alert_cooldown_min=30,
    )
    
    for field in CADENCE_REQUIRED_FIELDS:
        assert field in config
    assert config["max_gap_hours"] == 28
    assert config["grace_period_min"] == 10


def test_default_cadence_config_is_authoritative_and_stable():
    """Heart cadence 默认值必须只有一份 authoritative 定义。"""
    assert DEFAULT_CADENCE_CONFIG == {
        "max_gap_hours": 28,
        "retry_interval_min": 5,
        "retry_interval_max": 60,
    }
    assert default_cadence_config() == DEFAULT_CADENCE_CONFIG


def test_validate_cadence_config_catches_invalid_values():
    """非法数值应该被捕获。"""
    errors = validate_cadence_config({
        "max_gap_hours": -1,  # 必须是正整数
        "retry_interval_min": 10,
        "retry_interval_max": 5,  # min > max 是非法的
    })
    assert any("必须是正整数" in e for e in errors)
    assert any("不能大于" in e for e in errors)


def test_validate_cadence_config_passes_on_valid_config():
    """合法的 config 应该验证通过。"""
    config = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )
    errors = validate_cadence_config(config)
    assert errors == []


def test_resolve_cadence_config_uses_authoritative_default():
    """未传 cadence config 时必须回到统一默认值。"""
    resolved, errors = resolve_cadence_config(None)
    assert errors == []
    assert resolved == DEFAULT_CADENCE_CONFIG


def test_extract_session_report_handoff_returns_stable_fields():
    """heartbeat -> gate 的 handoff 字段必须固定。"""
    handoff = extract_session_report_handoff(
        {
            "status": "alert",
            "alerts": ["trace_recent_failures"],
            "gap_hours": 40.0,
            "latest_success_run": {"run_id": "run-old", "triggered_at": "2026-04-01T05:00:00+08:00"},
            "recent_failure_count": 3,
            "recent_success_count": 0,
            "trigger_info": {"trigger_source": "system", "trigger_profile": "heartbeat", "triggered_at": None},
            "error_summary": {"severity": "warning", "stage": "heartbeat", "messages": ["cadence warning"]},
        }
    )

    assert set(handoff.keys()) == SESSION_REPORT_HANDOFF_FIELDS
    assert handoff["health_overview"]["latest_success_run_id"] == "run-old"
    assert handoff["trigger_info"]["trigger_source"] == "system"
    assert handoff["error_summary"]["severity"] == "warning"


def test_merge_session_error_surface_routes_through_contract_builder():
    """调用方不应手写 session error dict，而应统一走 contract helper。"""
    merged = merge_session_error_surface(
        build_error_summary(severity="warning", stage="heartbeat", messages=["cadence warning"]),
        {"severity": "error", "stage": "gate", "messages": ["gate failed"]},
    )

    assert merged == {
        "severity": "error",
        "stage": "gate",
        "messages": ["cadence warning", "gate failed"],
    }


def test_build_health_check_launcher_inputs_owns_launcher_defaults():
    """健康检查脚本入口应只消费 launcher helper，而不是自己拼 cadence/trigger。"""
    launcher = build_health_check_launcher_inputs(
        triggered_at="2026-04-04T09:00:00+08:00",
        db_path="/tmp/fact.db",
        telegram_config={"bot_token": "bot", "chat_id": "chat"},
    )

    assert launcher["trigger_payload"]["trigger_source"] == "cron"
    assert launcher["trigger_payload"]["trigger_profile"] == "health-check"
    assert launcher["cadence_config"] == DEFAULT_CADENCE_CONFIG


def test_build_operator_gate_chain_bundle_owns_gate_invocation_chain():
    """gate 调用链的 health_overview/summary/operator_report 应由 contract 一次性产出。"""
    bundle = build_operator_gate_chain_bundle(
        health_payload={
            "status": "alert",
            "alerts": ["trace_recent_failures"],
            "gap_hours": 40.0,
            "latest_success_run": {"run_id": "run-old", "triggered_at": "2026-04-01T05:00:00+08:00"},
            "recent_failure_count": 3,
            "recent_success_count": 0,
            "trigger_info": {"triggered_at": None, "trigger_source": "system", "trigger_profile": "heartbeat"},
            "error_summary": {"severity": "warning", "stage": "heartbeat", "messages": ["cadence warning"]},
        },
        smoke_payload={
            "profile": "metadata-only",
            "summary": {"overall_status": "passed", "failed_tools": []},
            "operator_summary": {"recommended_action": ""},
        },
        report_path="/tmp/gate-report.json",
    )

    assert bundle["health_overview"]["latest_success_run_id"] == "run-old"
    assert bundle["summary"]["overall_status"] == "attention"
    assert bundle["operator_summary"]["recommended_action"] == "inspect_trace_health"
    assert bundle["trigger_info"]["trigger_profile"] == "heartbeat"
    assert bundle["error_summary"]["severity"] == "warning"
    assert "[Heart Gate] overall_status: attention" in bundle["summary_report"]


# Operator Trigger Payload Tests

def test_build_operator_trigger_payload_returns_complete_fields():
    """构建的 trigger payload 必须包含所有 contract 字段。"""
    payload = build_operator_trigger_payload(
        triggered_at="2026-04-03T09:00:00+08:00",
        trigger_source="cli",
        trigger_profile="health-check",
        db_path="/path/to/db.sqlite",
        telegram_config={"bot_token": "xxx", "chat_id": "yyy"},
        max_gap_hours=28,
        dry_run=True,
    )
    
    for field in TRIGGER_REQUIRED_FIELDS:
        assert field in payload
    assert payload["trigger_source"] == "cli"
    assert payload["db_path"] == "/path/to/db.sqlite"
    assert payload["dry_run"] is True


def test_build_operator_trigger_payload_normalizes_invalid_source():
    """非法 trigger_source 应该被归一化。"""
    payload = build_operator_trigger_payload(
        triggered_at="2026-04-03T09:00:00+08:00",
        trigger_source="invalid",
        trigger_profile="health-check",
        db_path="/path/to/db.sqlite",
    )
    assert payload["trigger_source"] == "cli"  # default fallback


def test_validate_operator_trigger_payload_catches_missing_fields():
    """缺少必填字段应该被捕获。"""
    errors = validate_operator_trigger_payload({"triggered_at": "2026-04-03T09:00:00+08:00"})
    missing = [e for e in errors if "缺少必填字段" in e]
    assert len(missing) >= 3  # 至少缺 trigger_source, trigger_profile, db_path


def test_validate_operator_trigger_payload_catches_type_errors():
    """类型错误应该被捕获。"""
    errors = validate_operator_trigger_payload({
        "triggered_at": "2026-04-03T09:00:00+08:00",
        "trigger_source": "cli",
        "trigger_profile": "health-check",
        "db_path": 123,  # 应该是 str
    })
    type_errors = [e for e in errors if "类型错误" in e or "必须是 str" in e]
    assert len(type_errors) >= 1


# Integration Test: heartbeat with cadence contract

def test_check_heartbeat_accepts_cadence_config(tmp_path):
    """heartbeat.check_heartbeat 应该接受 cadence_config 参数。"""
    from services.heart.heartbeat import check_heartbeat
    from solo_agent.tracing.tracer import init_trace_db
    from datetime import datetime, timedelta, timezone
    
    db_path = str(tmp_path / "fact.db")
    init_trace_db(db_path)
    
    # 使用统一的 cadence contract
    cadence = build_cadence_config(
        max_gap_hours=28,
        retry_interval_min=5,
        retry_interval_max=60,
    )
    
    now = datetime(2026, 4, 1, 9, 0, tzinfo=timezone(timedelta(hours=8)))
    result = check_heartbeat(db_path, cadence_config=cadence, now=now)
    
    # 应该返回结构化 verdict
    assert "status" in result
    assert "alerts" in result
    assert result["status"] in {"healthy", "alert", "unknown"}

# ── Empty String Validation Tests ─────────────────────────────


def test_validate_wake_payload_rejects_empty_wake_at():
    """wake_at 为空字符串应该被拒绝。"""
    errors = validate_wake_payload({
        "wake_at": "",  # 空字符串
        "wake_source": "cron",
        "wake_profile": "daily-briefing",
    })
    empty_errors = [e for e in errors if "不能为空字符串" in e and "wake_at" in e]
    assert len(empty_errors) == 1


def test_validate_wake_payload_rejects_empty_wake_profile():
    """wake_profile 为空字符串应该被拒绝。"""
    errors = validate_wake_payload({
        "wake_at": "2026-04-03T06:45:00+08:00",
        "wake_source": "cron",
        "wake_profile": "   ",  # 只包含空白
    })
    empty_errors = [e for e in errors if "不能为空字符串" in e and "wake_profile" in e]
    assert len(empty_errors) == 1


def test_validate_operator_trigger_payload_rejects_empty_triggered_at():
    """triggered_at 为空字符串应该被拒绝。"""
    errors = validate_operator_trigger_payload({
        "triggered_at": "",  # 空字符串
        "trigger_source": "cli",
        "trigger_profile": "health-check",
        "db_path": "/path/to/db.sqlite",
    })
    empty_errors = [e for e in errors if "不能为空字符串" in e and "triggered_at" in e]
    assert len(empty_errors) == 1


def test_validate_operator_trigger_payload_rejects_empty_trigger_profile():
    """trigger_profile 为空字符串应该被拒绝。"""
    errors = validate_operator_trigger_payload({
        "triggered_at": "2026-04-03T09:00:00+08:00",
        "trigger_source": "cli",
        "trigger_profile": "",  # 空字符串
        "db_path": "/path/to/db.sqlite",
    })
    empty_errors = [e for e in errors if "不能为空字符串" in e and "trigger_profile" in e]
    assert len(empty_errors) == 1


def test_validate_operator_trigger_payload_rejects_empty_db_path():
    """db_path 为空字符串应该被拒绝（关键风险修复）。"""
    errors = validate_operator_trigger_payload({
        "triggered_at": "2026-04-03T09:00:00+08:00",
        "trigger_source": "cli",
        "trigger_profile": "health-check",
        "db_path": "",  # 空字符串 - 这是关键风险点
    })
    empty_errors = [e for e in errors if "不能为空字符串" in e and "db_path" in e]
    assert len(empty_errors) == 1


def test_validate_operator_trigger_payload_accepts_valid_db_path():
    """合法的 db_path 应该通过验证。"""
    errors = validate_operator_trigger_payload({
        "triggered_at": "2026-04-03T09:00:00+08:00",
        "trigger_source": "cli",
        "trigger_profile": "health-check",
        "db_path": "/path/to/fact.db",  # 合法路径
    })
    # 应该没有关于 db_path 的错误
    db_errors = [e for e in errors if "db_path" in e]
    assert len(db_errors) == 0

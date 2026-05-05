"""Tests for the SQLite schema guardrail."""

import json

from services.sqlite_schema_guard import (
    FAILURE_CATEGORY_METADATA,
    OUTPUT_SCHEMA_VERSION,
    SQLITE_CONNECT_INVENTORY,
    SOURCE_ROOTS,
    audit_repo,
    default_repo_root,
    main,
)


def _expected_inventory_counts() -> dict[str, int]:
    counts = {"schema_root": 0, "consumer": 0}
    for usage_kind, _description in SQLITE_CONNECT_INVENTORY.values():
        counts[usage_kind] += 1
    return counts


def test_audit_repo_accepts_current_repo_layout() -> None:
    failures = audit_repo(default_repo_root())

    assert failures == []


def test_sqlite_inventory_covers_pack_a_read_model_modules() -> None:
    assert SQLITE_CONNECT_INVENTORY["services/src/services/app/knowledge/review_stats.py"] == (
        "consumer",
        "knowledge approval read-model summary reader",
    )
    assert SQLITE_CONNECT_INVENTORY["services/src/services/app/knowledge/material_pool_stats.py"] == (
        "consumer",
        "knowledge inbox material-pool read-model summary reader",
    )


def test_sqlite_inventory_covers_pack_d_governance_repair_helper() -> None:
    assert SQLITE_CONNECT_INVENTORY["services/src/services/app/world_intelligence_governance_repairs.py"] == (
        "consumer",
        "world intelligence dead-letter repair helper over shared fact db",
    )


def test_sqlite_inventory_covers_pack_e_hotlist_projection_reader() -> None:
    assert SQLITE_CONNECT_INVENTORY["services/src/services/app/world_intelligence_hotlist_projection.py"] == (
        "consumer",
        "frontdoor hotlist projection reader over shared fact db",
    )


def test_sqlite_inventory_covers_world_intelligence_mark_read_writer() -> None:
    assert SQLITE_CONNECT_INVENTORY["services/src/services/app/world_intelligence_mark_read.py"] == (
        "consumer",
        "world intelligence single-event read-state writer over shared fact db",
    )


def test_main_accepts_explicit_repo_root_argument(capsys) -> None:
    exit_code = main(["--repo-root", str(default_repo_root())])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] ok" in captured.out


def test_main_reports_failures_for_missing_repo_root(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(["--repo-root", str(missing_repo_root)])

    captured = capsys.readouterr()

    assert exit_code == 1
    assert "[sqlite-schema-guard] failed" in captured.out
    assert "sqlite inventory references missing file" in captured.out


def test_main_supports_json_output_for_success(capsys) -> None:
    exit_code = main(["--repo-root", str(default_repo_root()), "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "audit_result",
        "status": "ok",
        "exit_code": 0,
        "summary": {
            "inventory_entry_count": len(SQLITE_CONNECT_INVENTORY),
            "inventory_entries_by_kind": _expected_inventory_counts(),
            "managed_module_count": _expected_inventory_counts()["schema_root"],
            "source_root_count": len(SOURCE_ROOTS),
            "total_failures": 0,
            "failure_category_count": 0,
            "blocking_failure_count": 0,
            "warning_failure_count": 0,
        },
        "failure_count": 0,
        "failure_categories": {},
        "remediation_hints": {},
        "gated_categories": [],
        "triggered_failure_categories": {},
        "policy": {
            "strict": False,
            "fail_on_categories": [],
            "warn_on_categories": [],
            "blocking_failure_categories": {},
            "warning_failure_categories": {},
        },
        "failures": [],
        "next_steps": [
            {
                "code": "clean_guard_state",
                "detail": "当前 schema guard 通过，无需额外处理。",
                "severity": "info",
                "categories": [],
            }
        ],
    }


def test_main_can_write_audit_report_file_without_json_stdout(tmp_path, capsys) -> None:
    report_file = tmp_path / "reports" / "audit.json"

    exit_code = main(["--repo-root", str(default_repo_root()), "--report-file", str(report_file)])

    captured = capsys.readouterr()
    payload = json.loads(report_file.read_text(encoding="utf-8"))

    assert exit_code == 0
    assert "[sqlite-schema-guard] ok" in captured.out
    assert payload["result_kind"] == "audit_result"
    assert payload["status"] == "ok"
    assert payload["exit_code"] == 0
    assert payload["summary"]["inventory_entry_count"] == len(SQLITE_CONNECT_INVENTORY)
    assert payload["summary"]["inventory_entries_by_kind"] == _expected_inventory_counts()
    assert payload["next_steps"][0]["code"] == "clean_guard_state"
    assert payload["failure_count"] == 0


def test_main_supports_json_output_for_failures(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(["--repo-root", str(missing_repo_root), "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 1
    assert payload["schema_version"] == OUTPUT_SCHEMA_VERSION
    assert payload["result_kind"] == "audit_result"
    assert payload["status"] == "failed"
    assert payload["exit_code"] == 1
    assert payload["summary"]["total_failures"] == payload["failure_count"]
    assert payload["summary"]["failure_category_count"] == len(payload["failure_categories"])
    assert payload["summary"]["blocking_failure_count"] == sum(payload["triggered_failure_categories"].values())
    assert payload["failure_count"] > 0
    assert payload["failures"]
    assert payload["failure_categories"]["missing_inventory_file"] > 0
    assert payload["remediation_hints"]["missing_inventory_file"] == {
        "action": "inventory_cleanup",
        "remediation": "删除失效 inventory 条目，或恢复缺失文件后再重新运行 guard。",
    }
    assert any(step["code"] == "inventory_cleanup" for step in payload["next_steps"])
    assert payload["policy"]["blocking_failure_categories"]["missing_inventory_file"] > 0
    assert any("sqlite inventory references missing file" in failure for failure in payload["failures"])


def test_main_text_output_includes_failure_category_summary(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(["--repo-root", str(missing_repo_root)])

    captured = capsys.readouterr()

    assert exit_code == 1
    assert "[sqlite-schema-guard] failed" in captured.out
    assert "[summary]" in captured.out
    assert "[remediation]" in captured.out
    assert "[next-steps]" in captured.out
    assert "action=inventory_cleanup" in captured.out
    assert "missing_inventory_file" in captured.out


def test_main_fail_on_category_can_downgrade_non_matching_failures(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(
        [
            "--repo-root",
            str(missing_repo_root),
            "--fail-on-category",
            "schema_root_missing_ddl",
        ]
    )

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] warning" in captured.out
    assert "[gating]" in captured.out


def test_main_fail_on_category_keeps_matching_failures_blocking(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(
        [
            "--repo-root",
            str(missing_repo_root),
            "--fail-on-category",
            "missing_inventory_file",
        ]
    )

    captured = capsys.readouterr()

    assert exit_code == 1
    assert "[sqlite-schema-guard] failed" in captured.out
    assert "triggered=missing_inventory_file" in captured.out


def test_main_fail_on_category_is_reflected_in_json_output(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(
        [
            "--repo-root",
            str(missing_repo_root),
            "--json",
            "--fail-on-category",
            "schema_root_missing_ddl",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload["schema_version"] == OUTPUT_SCHEMA_VERSION
    assert payload["status"] == "warning"
    assert payload["exit_code"] == 0
    assert payload["summary"]["blocking_failure_count"] == 0
    assert payload["summary"]["warning_failure_count"] == payload["failure_count"]
    assert all(step["severity"] == "warning" for step in payload["next_steps"])
    assert payload["gated_categories"] == ["schema_root_missing_ddl"]
    assert payload["triggered_failure_categories"] == {}
    assert payload["policy"]["blocking_failure_categories"] == {}
    assert payload["policy"]["warning_failure_categories"]


def test_main_warn_on_category_can_downgrade_matching_failures(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(
        [
            "--repo-root",
            str(missing_repo_root),
            "--warn-on-category",
            "missing_inventory_file",
            "--warn-on-category",
            "missing_schema_root_module",
        ]
    )

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] warning" in captured.out
    assert "[policy]" in captured.out
    assert "warn_on_category=missing_inventory_file,missing_schema_root_module" in captured.out


def test_main_strict_overrides_warn_on_category(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(
        [
            "--repo-root",
            str(missing_repo_root),
            "--warn-on-category",
            "missing_inventory_file",
            "--warn-on-category",
            "missing_schema_root_module",
            "--strict",
        ]
    )

    captured = capsys.readouterr()

    assert exit_code == 1
    assert "[sqlite-schema-guard] failed" in captured.out
    assert "strict=yes" in captured.out


def test_main_warn_on_category_is_reflected_in_json_output(tmp_path, capsys) -> None:
    missing_repo_root = tmp_path / "missing-repo"

    exit_code = main(
        [
            "--repo-root",
            str(missing_repo_root),
            "--json",
            "--warn-on-category",
            "missing_inventory_file",
            "--warn-on-category",
            "missing_schema_root_module",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload["schema_version"] == OUTPUT_SCHEMA_VERSION
    assert payload["result_kind"] == "audit_result"
    assert payload["status"] == "warning"
    assert payload["exit_code"] == 0
    assert payload["summary"]["blocking_failure_count"] == 0
    assert payload["summary"]["warning_failure_count"] == payload["failure_count"]
    assert payload["next_steps"]
    assert payload["policy"]["strict"] is False
    assert payload["policy"]["warn_on_categories"] == [
        "missing_inventory_file",
        "missing_schema_root_module",
    ]
    assert payload["policy"]["blocking_failure_categories"] == {}
    assert payload["policy"]["warning_failure_categories"]["missing_inventory_file"] > 0


def test_main_can_list_failure_categories_in_text_mode(capsys) -> None:
    exit_code = main(["--list-categories"])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] categories" in captured.out
    assert "missing_inventory_file: inventory 中登记了文件，但仓库里不存在" in captured.out
    assert "schema_root_missing_ddl: schema_root 模块未在本地定义 schema DDL" in captured.out


def test_main_can_list_failure_categories_in_json_mode(capsys) -> None:
    exit_code = main(["--list-categories", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload["schema_version"] == OUTPUT_SCHEMA_VERSION
    assert payload["result_kind"] == "category_list"
    assert payload["status"] == "ok"
    assert payload["exit_code"] == 0
    assert payload["summary"] == {
        "known_category_count": len(FAILURE_CATEGORY_METADATA),
        "matched_category_count": len(payload["categories"]),
        "match_applied": False,
    }
    assert payload["next_steps"] == [
        {
            "code": "inspect_category_details",
            "detail": "对目标 category 运行 --explain-category，可查看 action 和 remediation。",
            "severity": "info",
            "categories": sorted(payload["categories"]),
            "match_applied": False,
        }
    ]
    assert payload["categories"]
    assert payload["category_details"]["missing_inventory_file"] == {
        "action": "inventory_cleanup",
        "remediation": "删除失效 inventory 条目，或恢复缺失文件后再重新运行 guard。",
    }
    assert payload["categories"]["missing_inventory_file"] == "inventory 中登记了文件，但仓库里不存在"
    assert payload["categories"]["schema_root_missing_ddl"] == "schema_root 模块未在本地定义 schema DDL"


def test_main_can_write_category_report_file(tmp_path, capsys) -> None:
    report_file = tmp_path / "reports" / "categories.json"

    exit_code = main(["--list-categories", "--match", "schema_root", "--report-file", str(report_file)])

    captured = capsys.readouterr()
    payload = json.loads(report_file.read_text(encoding="utf-8"))

    assert exit_code == 0
    assert "[sqlite-schema-guard] categories" in captured.out
    assert "[next-steps]" in captured.out
    assert payload["result_kind"] == "category_list"
    assert payload["summary"]["known_category_count"] == len(FAILURE_CATEGORY_METADATA)
    assert payload["summary"]["matched_category_count"] == len(payload["categories"])
    assert payload["summary"]["match_applied"] is True
    assert payload["next_steps"][0]["code"] == "inspect_category_details"
    assert payload["match"] == "schema_root"
    assert "schema_root_missing_connect" in payload["categories"]
    assert "schema_root_missing_ddl" in payload["categories"]
    assert payload["category_details"]["schema_root_missing_connect"]["action"] == "open_sqlite_in_schema_root"


def test_main_can_filter_listed_categories_by_match_in_text_mode(capsys) -> None:
    exit_code = main(["--list-categories", "--match", "schema_root"])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "schema_root_missing_connect" in captured.out
    assert "schema_root_missing_ddl" in captured.out
    assert "missing_inventory_file" not in captured.out


def test_main_can_filter_listed_categories_by_match_in_json_mode(capsys) -> None:
    exit_code = main(["--list-categories", "--match", "missing_inventory_file", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload["schema_version"] == OUTPUT_SCHEMA_VERSION
    assert payload["result_kind"] == "category_list"
    assert payload["exit_code"] == 0
    assert payload["summary"] == {
        "known_category_count": len(FAILURE_CATEGORY_METADATA),
        "matched_category_count": 1,
        "match_applied": True,
    }
    assert payload["next_steps"] == [
        {
            "code": "inspect_category_details",
            "detail": "对目标 category 运行 --explain-category，可查看 action 和 remediation。",
            "severity": "info",
            "categories": ["missing_inventory_file"],
            "match_applied": True,
        }
    ]
    assert payload["categories"] == {
        "missing_inventory_file": "inventory 中登记了文件，但仓库里不存在"
    }
    assert payload["category_details"] == {
        "missing_inventory_file": {
            "action": "inventory_cleanup",
            "remediation": "删除失效 inventory 条目，或恢复缺失文件后再重新运行 guard。",
        }
    }


def test_main_can_explain_single_category_in_text_mode(capsys) -> None:
    exit_code = main(["--explain-category", "rogue_schema_ddl"])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] category" in captured.out
    assert "rogue_schema_ddl" in captured.out
    assert "在非 schema_root 模块里定义了 schema DDL" in captured.out
    assert "action=move_schema_ddl" in captured.out
    assert "把 CREATE/ALTER/DROP 语句迁回声明的 schema_root 模块" in captured.out
    assert "[next-steps]" in captured.out


def test_main_can_explain_single_category_in_json_mode(capsys) -> None:
    exit_code = main(["--explain-category", "duplicate_schema_helper", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "category_explanation",
        "status": "ok",
        "exit_code": 0,
        "summary": {
            "known_category_count": len(FAILURE_CATEGORY_METADATA),
        },
        "category": "duplicate_schema_helper",
        "description": "重复定义了共享 schema helper",
        "action": "dedupe_helper",
        "remediation": "删除重复 helper，统一复用 services.sqlite_schema 里的共享实现。",
        "next_steps": [
            {
                "code": "dedupe_helper",
                "detail": "删除重复 helper，统一复用 services.sqlite_schema 里的共享实现。",
                "severity": "action",
                "categories": ["duplicate_schema_helper"],
            }
        ],
    }


def test_main_can_list_inventory_in_text_mode(capsys) -> None:
    exit_code = main(["--list-inventory"])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] inventory" in captured.out
    assert "services/src/services/youtube/state.py [schema_root]" in captured.out
    assert "solo-agent/src/solo_agent/core/fact_store_schema.py [schema_root]" in captured.out


def test_main_can_list_inventory_in_json_mode(capsys) -> None:
    exit_code = main(["--list-inventory", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload["schema_version"] == OUTPUT_SCHEMA_VERSION
    assert payload["result_kind"] == "inventory_list"
    assert payload["status"] == "ok"
    assert payload["exit_code"] == 0
    assert payload["summary"] == {
        "inventory_entry_count": len(SQLITE_CONNECT_INVENTORY),
        "matched_inventory_entry_count": len(SQLITE_CONNECT_INVENTORY),
        "inventory_entries_by_kind": _expected_inventory_counts(),
        "matched_inventory_entries_by_kind": _expected_inventory_counts(),
    }
    assert payload["next_steps"] == [
        {
            "code": "review_inventory_scope",
            "detail": "确认这些 inventory 条目仍然是实际的 sqlite 入口，并在新增 connect 时同步更新 inventory。",
            "severity": "info",
            "inventory_kind": None,
            "matched_entry_count": len(SQLITE_CONNECT_INVENTORY),
        }
    ]
    assert payload["match"] is None
    assert payload["inventory_kind"] is None
    assert payload["inventory"]["services/src/services/youtube/state.py"] == {
        "usage_kind": "schema_root",
        "description": SQLITE_CONNECT_INVENTORY["services/src/services/youtube/state.py"][1],
    }


def test_main_can_write_inventory_report_file(tmp_path, capsys) -> None:
    report_file = tmp_path / "reports" / "inventory.json"

    exit_code = main(
        [
            "--list-inventory",
            "--inventory-kind",
            "consumer",
            "--match",
            "reader",
            "--report-file",
            str(report_file),
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(report_file.read_text(encoding="utf-8"))

    assert exit_code == 0
    assert "[sqlite-schema-guard] inventory" in captured.out
    assert "[next-steps]" in captured.out
    assert payload["result_kind"] == "inventory_list"
    assert payload["summary"]["inventory_entry_count"] == len(SQLITE_CONNECT_INVENTORY)
    assert payload["summary"]["matched_inventory_entry_count"] == len(payload["inventory"])
    assert payload["summary"]["matched_inventory_entries_by_kind"]["consumer"] == len(payload["inventory"])
    assert payload["next_steps"][0]["code"] == "review_inventory_scope"
    assert payload["inventory_kind"] == "consumer"
    assert payload["match"] == "reader"
    assert payload["inventory"]


def test_main_can_filter_inventory_by_kind_and_match_in_text_mode(capsys) -> None:
    exit_code = main(["--list-inventory", "--inventory-kind", "schema_root", "--match", "youtube"])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "services/src/services/youtube/state.py [schema_root]" in captured.out
    assert "knowledge-base/src/knowledge_base/store.py" not in captured.out
    assert "solo-agent/src/solo_agent/core/fact_store_schema.py" not in captured.out


def test_main_can_filter_inventory_by_kind_and_match_in_json_mode(capsys) -> None:
    exit_code = main(["--list-inventory", "--inventory-kind", "schema_root", "--match", "youtube", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "inventory_list",
        "status": "ok",
        "exit_code": 0,
        "summary": {
            "inventory_entry_count": len(SQLITE_CONNECT_INVENTORY),
            "matched_inventory_entry_count": 1,
            "inventory_entries_by_kind": _expected_inventory_counts(),
            "matched_inventory_entries_by_kind": {
                "schema_root": 1,
                "consumer": 0,
            },
        },
        "match": "youtube",
        "inventory_kind": "schema_root",
        "next_steps": [
            {
                "code": "review_inventory_scope",
                "detail": "确认这些 inventory 条目仍然是实际的 sqlite 入口，并在新增 connect 时同步更新 inventory。",
                "severity": "info",
                "inventory_kind": "schema_root",
                "matched_entry_count": 1,
            }
        ],
        "inventory": {
            "services/src/services/youtube/state.py": {
                "usage_kind": "schema_root",
                "description": SQLITE_CONNECT_INVENTORY["services/src/services/youtube/state.py"][1],
            }
        },
    }


def test_main_reports_empty_inventory_match_in_text_mode(capsys) -> None:
    exit_code = main(["--list-inventory", "--inventory-kind", "consumer", "--match", "no-such-entry"])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] inventory" in captured.out
    assert "(no inventory entries matched: kind=consumer, match=no-such-entry)" in captured.out
    assert "[next-steps]" in captured.out


def test_main_reports_empty_inventory_match_in_json_mode(capsys) -> None:
    exit_code = main(["--list-inventory", "--inventory-kind", "consumer", "--match", "no-such-entry", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "inventory_list",
        "status": "ok",
        "exit_code": 0,
        "summary": {
            "inventory_entry_count": len(SQLITE_CONNECT_INVENTORY),
            "matched_inventory_entry_count": 0,
            "inventory_entries_by_kind": _expected_inventory_counts(),
            "matched_inventory_entries_by_kind": {
                "schema_root": 0,
                "consumer": 0,
            },
        },
        "match": "no-such-entry",
        "inventory_kind": "consumer",
        "next_steps": [
            {
                "code": "broaden_inventory_match",
                "detail": "当前 inventory 过滤条件没有命中条目，可放宽 --match 或调整 --inventory-kind。",
                "severity": "info",
                "inventory_kind": "consumer",
                "match_applied": True,
            }
        ],
        "inventory": {},
    }


def test_main_reports_match_without_list_categories_as_usage_error_text(capsys) -> None:
    exit_code = main(["--match", "schema_root"])

    captured = capsys.readouterr()

    assert exit_code == 2
    assert "[sqlite-schema-guard] error" in captured.out
    assert "--match 只能和 --list-categories 或 --list-inventory 一起使用" in captured.out
    assert "[next-steps]" in captured.out


def test_main_reports_match_without_list_categories_as_usage_error_json(capsys) -> None:
    exit_code = main(["--match", "schema_root", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 2
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "usage_error",
        "status": "error",
        "exit_code": 2,
        "summary": {"exit_code": 2},
        "error": "--match 只能和 --list-categories 或 --list-inventory 一起使用",
        "next_steps": [
            {
                "code": "fix_cli_arguments",
                "detail": "修正命令行参数组合后重新运行；可先用 --list-categories 或 --list-inventory 检查可用输入。",
                "severity": "action",
            }
        ],
    }


def test_main_can_write_usage_error_report_file(tmp_path, capsys) -> None:
    report_file = tmp_path / "reports" / "usage-error.json"

    exit_code = main(["--match", "schema_root", "--report-file", str(report_file)])

    captured = capsys.readouterr()
    payload = json.loads(report_file.read_text(encoding="utf-8"))

    assert exit_code == 2
    assert "[sqlite-schema-guard] error" in captured.out
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "usage_error",
        "status": "error",
        "exit_code": 2,
        "summary": {"exit_code": 2},
        "error": "--match 只能和 --list-categories 或 --list-inventory 一起使用",
        "next_steps": [
            {
                "code": "fix_cli_arguments",
                "detail": "修正命令行参数组合后重新运行；可先用 --list-categories 或 --list-inventory 检查可用输入。",
                "severity": "action",
            }
        ],
    }


def test_main_reports_conflicting_discovery_flags_as_usage_error_json(capsys) -> None:
    exit_code = main(["--list-categories", "--explain-category", "other", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 2
    assert payload["result_kind"] == "usage_error"
    assert payload["status"] == "error"
    assert payload["exit_code"] == 2
    assert payload["summary"] == {"exit_code": 2}
    assert payload["next_steps"][0]["code"] == "fix_cli_arguments"
    assert "--list-categories、--list-inventory 和 --explain-category 不能同时使用" in payload["error"]


def test_main_can_parse_report_file_from_equals_syntax(tmp_path, capsys) -> None:
    report_file = tmp_path / "reports" / "equals.json"

    exit_code = main([f"--report-file={report_file}", "--match", "schema_root", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    report_payload = json.loads(report_file.read_text(encoding="utf-8"))

    assert exit_code == 2
    assert payload["result_kind"] == "usage_error"
    assert payload["exit_code"] == 2
    assert payload["summary"] == {"exit_code": 2}
    assert report_payload == payload


def test_main_reports_inventory_kind_without_list_inventory_as_usage_error_json(capsys) -> None:
    exit_code = main(["--inventory-kind", "schema_root", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 2
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "usage_error",
        "status": "error",
        "exit_code": 2,
        "summary": {"exit_code": 2},
        "error": "--inventory-kind 只能和 --list-inventory 一起使用",
        "next_steps": [
            {
                "code": "fix_cli_arguments",
                "detail": "修正命令行参数组合后重新运行；可先用 --list-categories 或 --list-inventory 检查可用输入。",
                "severity": "action",
            }
        ],
    }


def test_main_reports_conflicting_inventory_and_category_discovery_flags(capsys) -> None:
    exit_code = main(["--list-categories", "--list-inventory", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 2
    assert payload["result_kind"] == "usage_error"
    assert payload["status"] == "error"
    assert payload["exit_code"] == 2
    assert payload["summary"] == {"exit_code": 2}
    assert payload["next_steps"][0]["code"] == "fix_cli_arguments"
    assert "--list-categories、--list-inventory 和 --explain-category 不能同时使用" in payload["error"]


def test_main_reports_empty_category_match_in_text_mode(capsys) -> None:
    exit_code = main(["--list-categories", "--match", "no-such-category"])

    captured = capsys.readouterr()

    assert exit_code == 0
    assert "[sqlite-schema-guard] categories" in captured.out
    assert "(no categories matched: no-such-category)" in captured.out


def test_main_reports_empty_category_match_in_json_mode(capsys) -> None:
    exit_code = main(["--list-categories", "--match", "no-such-category", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    assert payload == {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "category_list",
        "status": "ok",
        "exit_code": 0,
        "summary": {
            "known_category_count": len(FAILURE_CATEGORY_METADATA),
            "matched_category_count": 0,
            "match_applied": True,
        },
        "match": "no-such-category",
        "categories": {},
        "category_details": {},
        "next_steps": [
            {
                "code": "broaden_category_match",
                "detail": "当前 match 没命中任何 category，可放宽 --match 或直接省略它重新查看全量列表。",
                "severity": "info",
                "categories": [],
            }
        ],
    }


def test_audit_repo_flags_missing_shared_import_and_duplicate_helpers(tmp_path) -> None:
    repo_root = tmp_path
    managed_module = repo_root / "services" / "src" / "services" / "legacy_db.py"
    managed_module.parent.mkdir(parents=True, exist_ok=True)
    managed_module.write_text(
        """
def _ensure_schema_versions_table(conn):
    return None


def init_db(db_path):
    return db_path
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=("services/src/services/legacy_db.py",),
        source_roots=("services/src",),
    )

    assert any("missing shared sqlite schema imports" in failure for failure in failures)
    assert any("duplicate schema helper definitions" in failure for failure in failures)


def test_audit_repo_flags_schema_root_missing_sqlite_connect(tmp_path) -> None:
    repo_root = tmp_path
    managed_module = repo_root / "solo-agent" / "src" / "solo_agent" / "core" / "fact_store_schema.py"
    managed_module.parent.mkdir(parents=True, exist_ok=True)
    managed_module.write_text(
        """
from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)


def ensure_schema(conn):
    conn.execute(
        \"\"\"
        CREATE TABLE IF NOT EXISTS sample_items (
            id TEXT PRIMARY KEY
        )
        \"\"\"
    )
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=("solo-agent/src/solo_agent/core/fact_store_schema.py",),
        source_roots=("solo-agent/src",),
        sqlite_connect_inventory={
            "solo-agent/src/solo_agent/core/fact_store_schema.py": ("schema_root", "shared fact db schema root"),
        },
    )

    assert failures == [
        "solo-agent/src/solo_agent/core/fact_store_schema.py: schema_root inventory entry must open sqlite3 connections directly"
    ]


def test_audit_repo_flags_schema_root_missing_schema_ddl(tmp_path) -> None:
    repo_root = tmp_path
    managed_module = repo_root / "knowledge-base" / "src" / "knowledge_base" / "store.py"
    managed_module.parent.mkdir(parents=True, exist_ok=True)
    managed_module.write_text(
        """
import sqlite3

from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    record_schema_version,
)


def open_db(path):
    return sqlite3.connect(path)
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=("knowledge-base/src/knowledge_base/store.py",),
        source_roots=("knowledge-base/src",),
        sqlite_connect_inventory={
            "knowledge-base/src/knowledge_base/store.py": ("schema_root", "knowledge-base metadata db"),
        },
    )

    assert failures == [
        "knowledge-base/src/knowledge_base/store.py: schema_root inventory entry must define schema DDL locally"
    ]


def test_audit_repo_flags_untracked_sqlite_connect_usage(tmp_path) -> None:
    repo_root = tmp_path
    consumer = repo_root / "services" / "src" / "services" / "app" / "rogue_sqlite.py"
    consumer.parent.mkdir(parents=True, exist_ok=True)
    consumer.write_text(
        """
import sqlite3


def open_db(db_path):
    return sqlite3.connect(db_path)
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=("services/src",),
        sqlite_connect_inventory={},
    )

    assert failures == [
        "services/src/services/app/rogue_sqlite.py: sqlite3.connect usage is not declared in sqlite schema inventory"
    ]


def test_audit_repo_flags_untracked_sqlite_connect_usage_with_alias_import(tmp_path) -> None:
    repo_root = tmp_path
    consumer = repo_root / "services" / "src" / "services" / "app" / "rogue_sqlite_alias.py"
    consumer.parent.mkdir(parents=True, exist_ok=True)
    consumer.write_text(
        """
import sqlite3 as sq


def open_db(db_path):
    return sq.connect(db_path)
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=("services/src",),
        sqlite_connect_inventory={},
    )

    assert failures == [
        "services/src/services/app/rogue_sqlite_alias.py: sqlite3.connect usage is not declared in sqlite schema inventory"
    ]


def test_audit_repo_flags_untracked_sqlite_connect_usage_with_direct_import(tmp_path) -> None:
    repo_root = tmp_path
    consumer = repo_root / "services" / "src" / "services" / "app" / "rogue_sqlite_direct.py"
    consumer.parent.mkdir(parents=True, exist_ok=True)
    consumer.write_text(
        """
from sqlite3 import connect


def open_db(db_path):
    return connect(db_path)
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=("services/src",),
        sqlite_connect_inventory={},
    )

    assert failures == [
        "services/src/services/app/rogue_sqlite_direct.py: sqlite3.connect usage is not declared in sqlite schema inventory"
    ]


def test_audit_repo_flags_missing_inventory_files(tmp_path) -> None:
    repo_root = tmp_path

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=(),
        sqlite_connect_inventory={
            "services/src/services/app/missing.py": "shared fact db consumer"
        },
    )

    assert failures == [
        "sqlite inventory references missing file: services/src/services/app/missing.py"
    ]


def test_audit_repo_flags_schema_ddl_outside_schema_root(tmp_path) -> None:
    repo_root = tmp_path
    rogue_schema = repo_root / "solo-agent" / "src" / "solo_agent" / "core" / "rogue_schema.py"
    rogue_schema.parent.mkdir(parents=True, exist_ok=True)
    rogue_schema.write_text(
        """
def build_schema(conn):
    conn.execute(
        \"\"\"
        CREATE TABLE IF NOT EXISTS rogue_events (
            id TEXT PRIMARY KEY
        )
        \"\"\"
    )
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=("solo-agent/src",),
        sqlite_connect_inventory={},
    )

    assert failures == [
        "solo-agent/src/solo_agent/core/rogue_schema.py: schema DDL is only allowed in declared schema roots"
    ]


def test_audit_repo_flags_create_index_outside_schema_root(tmp_path) -> None:
    repo_root = tmp_path
    rogue_schema = repo_root / "services" / "src" / "services" / "app" / "rogue_index.py"
    rogue_schema.parent.mkdir(parents=True, exist_ok=True)
    rogue_schema.write_text(
        """
def build_index(conn):
    conn.execute(
        \"\"\"
        CREATE INDEX IF NOT EXISTS idx_rogue_events_created_at
        ON rogue_events(created_at)
        \"\"\"
    )
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=("services/src",),
        sqlite_connect_inventory={},
    )

    assert failures == [
        "services/src/services/app/rogue_index.py: schema DDL is only allowed in declared schema roots"
    ]


def test_audit_repo_flags_drop_view_outside_schema_root(tmp_path) -> None:
    repo_root = tmp_path
    rogue_schema = repo_root / "knowledge-base" / "src" / "knowledge_base" / "rogue_drop.py"
    rogue_schema.parent.mkdir(parents=True, exist_ok=True)
    rogue_schema.write_text(
        """
def drop_view(conn):
    conn.execute("DROP VIEW IF EXISTS orphaned_view")
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=("knowledge-base/src",),
        sqlite_connect_inventory={},
    )

    assert failures == [
        "knowledge-base/src/knowledge_base/rogue_drop.py: schema DDL is only allowed in declared schema roots"
    ]


def test_audit_repo_flags_duplicate_column_helper_definitions(tmp_path) -> None:
    repo_root = tmp_path
    managed_module = repo_root / "services" / "src" / "services" / "taskforge" / "store.py"
    managed_module.parent.mkdir(parents=True, exist_ok=True)
    managed_module.write_text(
        """
from services.sqlite_schema import ensure_schema_versions_table


def _ensure_table_column(conn, table_name, column_name, column_def):
    return (conn, table_name, column_name, column_def)
        """.strip()
        + "\n",
        encoding="utf-8",
    )

    failures = audit_repo(
        repo_root,
        managed_modules=(),
        source_roots=("services/src",),
        sqlite_connect_inventory={},
    )

    assert failures == [
        "services/src/services/taskforge/store.py: duplicate schema helper definitions: _ensure_table_column"
    ]

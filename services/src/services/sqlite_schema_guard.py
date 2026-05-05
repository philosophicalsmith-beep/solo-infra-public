"""Guardrails for shared SQLite schema lifecycle usage.

Spine S4 ownership: sqlite schema lifecycle inventory / guardrail entrypoint.
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import re
import sys
from typing import Never, Sequence, cast


SQLITE_CONNECT_INVENTORY: dict[str, tuple[str, str]] = {
    "knowledge-base/src/knowledge_base/store.py": ("schema_root", "knowledge-base metadata db"),
    "knowledge-base/src/knowledge_base/fts_index.py": (
        "schema_root",
        "knowledge-base FTS virtual table schema root",
    ),
    "knowledge-base/src/knowledge_base/run_kb.py": ("consumer", "knowledge-base CLI sqlite reader/writer"),
    "services/src/services/sqlite_runtime.py": ("consumer", "shared sqlite runtime connection policy helper"),
    "services/src/services/knowledge/runtime.py": ("consumer", "knowledge db runtime readonly connection helper"),
    "services/src/services/event_bus/bus.py": ("schema_root", "services event bus ledger db"),
    "services/src/services/heart/heartbeat.py": ("consumer", "trace db health reader"),
    "services/src/services/app/event_history.py": ("consumer", "fact db event history cross-date reader"),
    "services/src/services/app/operator_kpi_summary.py": ("consumer", "operator kpi summary reader"),
    "services/src/services/app/judgment_review.py": ("consumer", "fact db judgment review reader"),
    "services/src/services/app/knowledge/base_search.py": ("consumer", "knowledge base search reader"),
    "services/src/services/app/formal_knowledge_governance.py": (
        "consumer",
        "knowledge base formal governance reader/writer",
    ),
    "services/src/services/app/knowledge/feedback_lane.py": (
        "consumer",
        "knowledge base feedback lane reader/writer",
    ),
    "services/src/services/app/knowledge_pipeline/semantic_triage.py": (
        "consumer",
        "knowledge triage runner feedback-context reader over knowledge db",
    ),
    "services/src/services/app/knowledge/frontdoor.py": (
        "consumer",
        "knowledge base human frontdoor reader",
    ),
    "services/src/services/app/knowledge/review_stats.py": (
        "consumer",
        "knowledge approval read-model summary reader",
    ),
    "services/src/services/app/knowledge/material_pool_stats.py": (
        "consumer",
        "knowledge inbox material-pool read-model summary reader",
    ),
    "services/src/services/app/knowledge/merge_assistant.py": (
        "consumer",
        "knowledge base CKR merge assistant reader/writer",
    ),
    "services/src/services/app/knowledge/wiki_bridge_adapter.py": (
        "consumer",
        "knowledge layer wiki bridge reader over shared fact db",
    ),
    "services/src/services/app/knowledge/wiki_compile.py": ("consumer", "knowledge wiki compile reader"),
    "services/src/services/app/intelligence/schema.py": (
        "schema_root",
        "world intelligence raw/event tables in shared fact db",
    ),
    "services/src/services/app/intelligence/ingest.py": (
        "consumer",
        "world intelligence raw ingest reader/writer over shared fact db",
    ),
    "services/src/services/app/intelligence/build.py": (
        "consumer",
        "world intelligence build reader/writer over shared fact db",
    ),
    "services/src/services/app/intelligence/build_deadline.py": (
        "consumer",
        "world intelligence deadline and retry helpers over shared fact db",
    ),
    "services/src/services/app/intelligence/build_merge.py": (
        "consumer",
        "world intelligence merge-stage reader/writer helpers over shared fact db",
    ),
    "services/src/services/app/intelligence/build_localization.py": (
        "consumer",
        "world intelligence localization retry and repair helpers over shared fact db",
    ),
    "services/src/services/app/intelligence/build_storage.py": (
        "consumer",
        "world intelligence event and processing-run storage helpers over shared fact db",
    ),
    "services/src/services/app/world_intelligence_bundle.py": (
        "consumer",
        "world intelligence bundle reader over shared fact db",
    ),
    "services/src/services/app/world_intelligence_batch_actions.py": (
        "consumer",
        "world intelligence bounded batch action reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_feedback.py": (
        "consumer",
        "world intelligence append-only feedback receipt writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_mark_read.py": (
        "consumer",
        "world intelligence single-event read-state writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_governance_actions.py": (
        "consumer",
        "world intelligence governance action preview reader over shared fact db",
    ),
    "services/src/services/app/world_intelligence_frontdoor.py": (
        "consumer",
        "world intelligence frontdoor reader over shared fact db",
    ),
    "services/src/services/app/world_intelligence_unified_search.py": (
        "consumer",
        "world intelligence unified search reader over shared fact and knowledge dbs",
    ),
    "services/src/services/app/world_intelligence_read_state.py": (
        "consumer",
        "world intelligence read-state writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_archive.py": (
        "consumer",
        "world intelligence archive export reader over shared fact db",
    ),
    "services/src/services/app/intelligence/geo.py": (
        "consumer",
        "world intelligence geo migration reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_entities.py": (
        "schema_root",
        "world intelligence entity graph tables in shared fact db",
    ),
    "services/src/services/app/world_intelligence_manual_ops.py": (
        "consumer",
        "world intelligence manual event operations over shared fact db",
    ),
    "services/src/services/app/world_intelligence_governance_contract.py": (
        "consumer",
        "world intelligence governance mutation contract over shared fact db",
    ),
    "services/src/services/app/world_intelligence_governance_repairs.py": (
        "consumer",
        "world intelligence dead-letter repair helper over shared fact db",
    ),
    "services/src/services/app/world_intelligence_governance_queue.py": (
        "consumer",
        "world intelligence governance queue reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_governance_worker.py": (
        "consumer",
        "world intelligence governance worker reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_governance_memory.py": (
        "consumer",
        "world intelligence governance memory reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_eval.py": (
        "schema_root",
        "world intelligence offline eval case and run tables in shared fact db",
    ),
    "services/src/services/app/observability/genai_trace.py": (
        "schema_root",
        "shared GenAI trace and queue observability tables",
    ),
    "services/src/services/app/knowledge_graph.py": (
        "schema_root",
        "lightweight SQLite knowledge graph tables for intelligence and CKR objects",
    ),
    "services/src/services/app/world_intelligence_freshrss_readback.py": (
        "consumer",
        "world intelligence FreshRSS machine-consumption readback writer",
    ),
    "services/src/services/app/world_intelligence_obsidian.py": (
        "consumer",
        "world intelligence obsidian wiki export reader over shared fact db",
    ),
    "services/src/services/app/world_intelligence_cn_hotlist.py": (
        "consumer",
        "frontdoor hotlist reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_hotlist_projection.py": (
        "consumer",
        "frontdoor hotlist projection reader over shared fact db",
    ),
    "services/src/services/app/world_intelligence_backlog_health.py": (
        "consumer",
        "world intelligence backlog health reader over shared fact db",
    ),
    "services/src/services/app/world_intelligence_deploy.py": (
        "consumer",
        "production deploy preflight reader for knowledge view registry output paths",
    ),
    "services/src/services/app/world_intelligence_duplicate_candidates.py": (
        "consumer",
        "world intelligence duplicate candidate reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_governance_suggestions.py": (
        "consumer",
        "world intelligence governance suggestion advisory reader/writer over shared fact db",
    ),
    "services/src/services/app/world_intelligence_trust_read_model.py": (
        "consumer",
        "world intelligence event trust read model over shared fact db",
    ),
    "services/src/services/app/content_workspace.py": (
        "schema_root",
        "Content Workspace V1 headline project/evidence/draft tables in shared fact db",
    ),
    "services/src/services/app/knowledge_backlog_health.py": (
        "consumer",
        "knowledge layer backlog health reader over knowledge db",
    ),
    "services/src/services/app/knowledge/retrieval_health.py": (
        "consumer",
        "knowledge retrieval health smoke-test reader over knowledge db",
    ),
    "services/src/services/app/experience_memory.py": ("schema_root", "experience memory backtest tables in shared fact db"),
    "services/src/services/app/knowledge/index_sync.py": ("consumer", "knowledge layer dirty flag reader/writer for index sync"),
    "services/src/services/app/knowledge/process.py": ("consumer", "knowledge layer unified processing pipeline"),
    "services/src/services/app/knowledge_freshrss_readback.py": (
        "consumer",
        "knowledge layer FreshRSS machine-consumption readback writer",
    ),
    "services/src/services/app/task_weekly_review.py": ("consumer", "trace and taskforge weekly review reader"),
    "services/src/services/app/weekly_data_aggregator.py": ("consumer", "cross-module weekly review data reader"),
    "services/src/services/app/weekly_stats.py": ("consumer", "shared fact db weekly stats reader"),
    "services/src/services/app/lifelog_weekly_review.py": ("consumer", "lifelog habit weekly review reader"),
    "services/src/services/app/lifelog_monthly_review.py": ("consumer", "lifelog habit monthly review reader"),
    "services/src/services/app/wealthpulse_control.py": ("consumer", "wealthpulse control reader"),
    "services/src/services/app/wealthpulse_holding_detail.py": ("consumer", "wealthpulse holding detail reader"),
    "services/src/services/app/wealthpulse_news_linker.py": ("consumer", "wealthpulse holding-news linker reader"),
    "services/src/services/lifelog/habits.py": ("schema_root", "lifelog habit tables in shared fact db"),
    "services/src/services/lifelog/skill_log.py": ("schema_root", "lifelog skill learning tables in shared fact db"),
    "services/src/services/lifelog/time_allocation.py": ("schema_root", "lifelog time allocation tables in shared fact db"),
    "services/src/services/netweave/store.py": ("schema_root", "netweave contact/interaction tables in shared fact db"),
    "services/src/services/taskforge/attention_triage.py": (
        "schema_root",
        "taskforge attention triage tables in shared fact db",
    ),
    "services/src/services/wealthpulse/store.py": ("schema_root", "wealthpulse holding/trade tables in shared fact db"),
    "services/src/services/taskforge/store.py": ("schema_root", "taskforge tables in shared fact db"),
    "services/src/services/youtube/state.py": ("schema_root", "youtube intake state db"),
    "solo-agent/src/solo_agent/core/fact_store_archive_commit_audit.py": (
        "consumer",
        "shared fact db parent commit audit reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_archive_commit_updates.py": (
        "consumer",
        "shared fact db parent commit audit updater",
    ),
    "solo-agent/src/solo_agent/core/fact_store_archive_exports.py": (
        "consumer",
        "shared fact db archive export reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_cluster_events.py": (
        "consumer",
        "shared fact db event cluster reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_db.py": ("consumer", "shared fact db connection helper"),
    "solo-agent/src/solo_agent/core/fact_store_schema.py": ("schema_root", "shared fact db schema root"),
    "solo-agent/src/solo_agent/core/fact_store_shadow.py": (
        "consumer",
        "shared fact db event settlement shadow reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_shadow_eval.py": (
        "consumer",
        "shared fact db event shadow evaluation reader",
    ),
    "solo-agent/src/solo_agent/core/fact_store_shadow_relation_audit.py": (
        "consumer",
        "shared fact db relation audit reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_control_plane_write_audit.py": (
        "consumer",
        "shared fact db control-plane bounded write ledger reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_shadow_soft_merge_audit.py": (
        "consumer",
        "shared fact db soft-merge audit reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_snapshot_daily.py": (
        "consumer",
        "shared fact db daily window and batch audit reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_snapshot_ingest.py": (
        "consumer",
        "shared fact db snapshot ingest reader/writer",
    ),
    "solo-agent/src/solo_agent/core/fact_store_topic_research.py": (
        "consumer",
        "shared fact db topic research reader/writer",
    ),
    "solo-agent/src/solo_agent/tracing/tracer.py": ("schema_root", "trace db schema root"),
    "solo-agent/src/solo_agent/control_plane/web_console.py": ("schema_root", "web operator BI export sqlite pack"),
    "solo-agent/src/solo_agent/control_plane/read_models.py": (
        "consumer",
        "control plane read model unified receipt search over shared fact db and knowledge db",
    ),
    "services/src/services/app/world_intelligence_classification_rescue.py": (
        "consumer",
        "world intelligence classification dead-letter rescue reader/writer over shared fact db",
    ),
    "services/src/services/app/topic_research/storage.py": (
        "schema_root",
        "topic research runs/findings/watchlist tables in shared fact db",
    ),
    "services/src/services/app/knowledge/knowledge_dead_letter_ops.py": (
        "consumer",
        "knowledge inbox dead-letter rescue/ignore reader/writer over knowledge db",
    ),
}

MANAGED_MODULES = tuple(
    path
    for path, (usage_kind, _description) in SQLITE_CONNECT_INVENTORY.items()
    if usage_kind == "schema_root"
)

SOURCE_ROOTS = (
    "services/src",
    "solo-agent/src",
    "knowledge-base/src",
)

SHARED_HELPER_PATH = "services/src/services/sqlite_schema.py"
SHARED_IMPORT_EXEMPT_SCHEMA_ROOTS = frozenset(
    {
        "solo-agent/src/solo_agent/control_plane/web_console.py",
        "services/src/services/app/world_intelligence_entities.py",
    }
)
REQUIRED_SHARED_IMPORTS = frozenset(
    {
        "assert_supported_schema_version",
        "ensure_schema_versions_table",
        "record_schema_version",
    }
)
FORBIDDEN_HELPER_DEFINITIONS = frozenset(
    {
        "_ensure_schema_versions_table",
        "_get_schema_version",
        "_assert_supported_schema_version",
        "_record_schema_version",
        "_ensure_table_column",
        "_ensure_column_exists",
        "_ensure_documents_column",
        "ensure_schema_versions_table",
        "ensure_table_column",
        "get_schema_version",
        "assert_supported_schema_version",
        "record_schema_version",
    }
)
SCHEMA_DDL_PATTERN = re.compile(
    r"""
    CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|VIEW|TRIGGER)\s+(?:IF\s+NOT\s+EXISTS\s+)?
    |DROP\s+(?:TABLE|INDEX|VIEW|TRIGGER)\s+(?:IF\s+EXISTS\s+)?
    |ALTER\s+TABLE\b
    """,
    re.IGNORECASE | re.DOTALL | re.VERBOSE,
)
OUTPUT_SCHEMA_VERSION = 1
FAILURE_CATEGORY_CHOICES = (
    "missing_inventory_file",
    "untracked_sqlite_connect",
    "rogue_schema_ddl",
    "duplicate_schema_helper",
    "missing_schema_root_module",
    "missing_shared_import",
    "schema_root_missing_connect",
    "schema_root_missing_ddl",
    "other",
)
INVENTORY_USAGE_KIND_CHOICES = (
    "schema_root",
    "consumer",
)
FAILURE_CATEGORY_METADATA: dict[str, dict[str, str]] = {
    "missing_inventory_file": {
        "description": "inventory 中登记了文件，但仓库里不存在",
        "keywords": "inventory missing file",
        "action": "inventory_cleanup",
        "remediation": "删除失效 inventory 条目，或恢复缺失文件后再重新运行 guard。",
    },
    "untracked_sqlite_connect": {
        "description": "发现未登记到 inventory 的 sqlite3.connect 使用",
        "keywords": "inventory sqlite connect consumer",
        "action": "inventory_register",
        "remediation": "把该模块加入 sqlite inventory，并标明它是 consumer 还是 schema_root。",
    },
    "rogue_schema_ddl": {
        "description": "在非 schema_root 模块里定义了 schema DDL",
        "keywords": "schema ddl rogue create alter drop",
        "action": "move_schema_ddl",
        "remediation": "把 CREATE/ALTER/DROP 语句迁回声明的 schema_root 模块，只在 schema_root 维护 DDL。",
    },
    "duplicate_schema_helper": {
        "description": "重复定义了共享 schema helper",
        "keywords": "duplicate helper schema",
        "action": "dedupe_helper",
        "remediation": "删除重复 helper，统一复用 services.sqlite_schema 里的共享实现。",
    },
    "missing_schema_root_module": {
        "description": "inventory 声明的 schema_root 模块缺失",
        "keywords": "schema_root module missing inventory",
        "action": "restore_schema_root",
        "remediation": "恢复缺失的 schema_root 文件，或把 inventory 改到当前真实的 schema_root 模块。",
    },
    "missing_shared_import": {
        "description": "schema_root 模块缺少共享 sqlite schema helper 导入",
        "keywords": "schema_root import helper missing",
        "action": "import_shared_helper",
        "remediation": "在 schema_root 模块导入并使用 ensure_schema_versions_table / record_schema_version / assert_supported_schema_version。",
    },
    "schema_root_missing_connect": {
        "description": "schema_root 模块未直接打开 sqlite3 连接",
        "keywords": "schema_root connect sqlite",
        "action": "open_sqlite_in_schema_root",
        "remediation": "让 schema_root 模块自己直接调用 sqlite3.connect，而不是完全依赖外部传入连接。",
    },
    "schema_root_missing_ddl": {
        "description": "schema_root 模块未在本地定义 schema DDL",
        "keywords": "schema_root ddl create alter drop",
        "action": "define_schema_ddl",
        "remediation": "把表结构 DDL 保留在 schema_root 模块本地，避免只剩 helper 调用或外部拼接 SQL。",
    },
    "other": {
        "description": "未归类的守卫失败",
        "keywords": "other uncategorized fallback",
        "action": "inspect_failure",
        "remediation": "先查看原始 failure 文案定位模块，再补充 guard 分类或修复对应代码。",
    },
}


class GuardCliError(ValueError):
    """Raised for user-facing CLI usage errors."""


class GuardArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise GuardCliError(message)


def default_repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def audit_repo(
    repo_root: Path,
    *,
    managed_modules: tuple[str, ...] = MANAGED_MODULES,
    source_roots: tuple[str, ...] = SOURCE_ROOTS,
    shared_helper_path: str = SHARED_HELPER_PATH,
    sqlite_connect_inventory: dict[str, tuple[str, str]] | dict[str, str] = SQLITE_CONNECT_INVENTORY,
) -> list[str]:
    failures: list[str] = []
    resolved_repo_root = repo_root.resolve()
    declared_sqlite_connect_paths = set(sqlite_connect_inventory)
    allowed_schema_ddl_paths = set(managed_modules)
    allowed_schema_ddl_paths.add(shared_helper_path)

    for inventory_relative_path in sorted(declared_sqlite_connect_paths):
        inventory_path = resolved_repo_root / inventory_relative_path
        if not inventory_path.exists():
            failures.append(f"sqlite inventory references missing file: {inventory_relative_path}")

    for managed_relative_path in managed_modules:
        managed_path = resolved_repo_root / managed_relative_path
        if not managed_path.exists():
            failures.append(f"missing managed sqlite schema module: {managed_relative_path}")
            continue
        tree = _parse_python_file(managed_path)
        file_text = managed_path.read_text(encoding="utf-8")
        imported_names = _collect_shared_import_names(tree)
        missing_imports = REQUIRED_SHARED_IMPORTS - imported_names
        if missing_imports and managed_relative_path not in SHARED_IMPORT_EXEMPT_SCHEMA_ROOTS:
            failures.append(
                f"{managed_relative_path}: missing shared sqlite schema imports: {', '.join(sorted(missing_imports))}"
            )
        if not _uses_sqlite_connect(tree):
            failures.append(
                f"{managed_relative_path}: schema_root inventory entry must open sqlite3 connections directly"
            )
        if not _uses_schema_ddl(file_text):
            failures.append(
                f"{managed_relative_path}: schema_root inventory entry must define schema DDL locally"
            )

    allowed_helper_path = (resolved_repo_root / shared_helper_path).resolve()
    for python_file in _iter_python_files(resolved_repo_root, source_roots):
        relative_path = python_file.relative_to(resolved_repo_root).as_posix()
        if python_file.resolve() == allowed_helper_path:
            continue
        tree = _parse_python_file(python_file)
        file_text = python_file.read_text(encoding="utf-8")
        duplicate_helpers = _collect_defined_helper_names(tree)
        if duplicate_helpers:
            failures.append(
                f"{relative_path}: duplicate schema helper definitions: {', '.join(sorted(duplicate_helpers))}"
            )
        if _uses_sqlite_connect(tree) and relative_path not in declared_sqlite_connect_paths:
            failures.append(
                f"{relative_path}: sqlite3.connect usage is not declared in sqlite schema inventory"
            )
        if _uses_schema_ddl(file_text) and relative_path not in allowed_schema_ddl_paths:
            failures.append(
                f"{relative_path}: schema DDL is only allowed in declared schema roots"
            )

    return sorted(failures)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = GuardArgumentParser(description="Audit shared SQLite schema lifecycle usage.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=default_repo_root(),
        help="仓库根目录路径，默认使用当前 solo-infra 仓库根目录",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以 JSON 输出检查结果，便于脚本或 CI 消费",
    )
    parser.add_argument(
        "--report-file",
        type=Path,
        help="把结构化 JSON 结果额外写入指定文件，便于脚本或 CI 留档",
    )
    parser.add_argument(
        "--fail-on-category",
        dest="fail_on_categories",
        action="append",
        choices=FAILURE_CATEGORY_CHOICES,
        help="只让指定 failure category 阻断退出码；可重复传入多个类别",
    )
    parser.add_argument(
        "--warn-on-category",
        dest="warn_on_categories",
        action="append",
        choices=FAILURE_CATEGORY_CHOICES,
        help="把指定 failure category 降级为 warning；可重复传入多个类别",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="启用严格模式：只要有 failure 就阻断退出码，覆盖 warn/fail category 策略",
    )
    parser.add_argument(
        "--list-categories",
        action="store_true",
        help="列出可用的 failure categories，然后直接退出",
    )
    parser.add_argument(
        "--list-inventory",
        action="store_true",
        help="列出 sqlite schema inventory 中登记的模块，然后直接退出",
    )
    parser.add_argument(
        "--match",
        help="只列出名称、说明或路径中命中的条目（需配合 --list-categories 或 --list-inventory）",
    )
    parser.add_argument(
        "--inventory-kind",
        choices=INVENTORY_USAGE_KIND_CHOICES,
        help="只列出指定 usage_kind 的 inventory 条目（需配合 --list-inventory）",
    )
    parser.add_argument(
        "--explain-category",
        choices=FAILURE_CATEGORY_CHOICES,
        help="查看单个 failure category 的详细说明，然后直接退出",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parsed_argv = list(argv) if argv is not None else sys.argv[1:]
    wants_json = _argv_requests_json(parsed_argv)
    report_file = _argv_report_file(parsed_argv)
    try:
        args = build_arg_parser().parse_args(parsed_argv)
        report_file = args.report_file
        if args.match and not (args.list_categories or args.list_inventory):
            raise GuardCliError("--match 只能和 --list-categories 或 --list-inventory 一起使用")
        if args.inventory_kind and not args.list_inventory:
            raise GuardCliError("--inventory-kind 只能和 --list-inventory 一起使用")
        discovery_flags = (
            bool(args.list_categories),
            bool(args.list_inventory),
            bool(args.explain_category),
        )
        if sum(discovery_flags) > 1:
            raise GuardCliError("--list-categories、--list-inventory 和 --explain-category 不能同时使用")
    except GuardCliError as exc:
        _print_cli_error(str(exc), as_json=wants_json, report_file=report_file)
        return 2

    if args.explain_category:
        _print_category_explanation(args.explain_category, as_json=args.json, report_file=args.report_file)
        return 0
    if args.list_categories:
        _print_categories(as_json=args.json, match=args.match, report_file=args.report_file)
        return 0
    if args.list_inventory:
        _print_inventory(
            as_json=args.json,
            match=args.match,
            usage_kind=args.inventory_kind,
            report_file=args.report_file,
        )
        return 0

    failures = audit_repo(args.repo_root)
    failure_categories = _summarize_failure_categories(failures)
    blocking_failure_categories, warning_failure_categories = _split_failure_categories(
        failure_categories,
        strict=args.strict,
        fail_on_categories=args.fail_on_categories or [],
        warn_on_categories=args.warn_on_categories or [],
    )
    exit_code = 1 if blocking_failure_categories else 0
    policy = _build_policy_summary(
        strict=args.strict,
        fail_on_categories=args.fail_on_categories or [],
        warn_on_categories=args.warn_on_categories or [],
        blocking_failure_categories=blocking_failure_categories,
        warning_failure_categories=warning_failure_categories,
    )

    _print_result(
        failures,
        failure_categories=failure_categories,
        gated_categories=args.fail_on_categories or [],
        triggered_failure_categories=blocking_failure_categories,
        warning_failure_categories=warning_failure_categories,
        policy=policy,
        as_json=args.json,
        exit_code=exit_code,
        report_file=args.report_file,
    )
    return exit_code


def _print_result(
    failures: list[str],
    *,
    failure_categories: dict[str, int],
    gated_categories: list[str],
    triggered_failure_categories: dict[str, int],
    warning_failure_categories: dict[str, int],
    policy: dict[str, object],
    as_json: bool,
    exit_code: int,
    report_file: Path | None,
) -> None:
    status = _status_label(failures, exit_code)
    remediation_hints = _remediation_hints(sorted(failure_categories))
    next_steps = _next_steps_for_audit_result(
        status=status,
        remediation_hints=remediation_hints,
        blocking_failure_categories=triggered_failure_categories,
        warning_failure_categories=warning_failure_categories,
    )
    payload = {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "audit_result",
        "status": status,
        "exit_code": exit_code,
        "summary": _build_audit_summary(
            failures=failures,
            failure_categories=failure_categories,
            blocking_failure_categories=triggered_failure_categories,
            warning_failure_categories=warning_failure_categories,
        ),
        "failure_count": len(failures),
        "failure_categories": failure_categories,
        "remediation_hints": remediation_hints,
        "gated_categories": gated_categories,
        "triggered_failure_categories": triggered_failure_categories,
        "policy": policy,
        "failures": failures,
        "next_steps": next_steps,
    }
    _write_report_file(payload, report_file)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
        return

    if failures:
        strict = cast(bool, policy["strict"])
        fail_on_categories = cast(list[str], policy["fail_on_categories"])
        warn_on_categories = cast(list[str], policy["warn_on_categories"])
        print(f"[sqlite-schema-guard] {status}")
        if failure_categories:
            print("[summary]")
            for category, count in sorted(failure_categories.items()):
                print(f"- {category}: {count}")
            print("[remediation]")
            for category, hint in remediation_hints.items():
                print(f"- {category}: action={hint['action']}; remediation={hint['remediation']}")
        _print_next_steps(next_steps)
        if strict or fail_on_categories or warn_on_categories:
            print("[policy]")
            print(f"- strict={'yes' if strict else 'no'}")
            print(
                f"- fail_on_category={','.join(fail_on_categories) if fail_on_categories else 'none'}"
            )
            print(
                f"- warn_on_category={','.join(warn_on_categories) if warn_on_categories else 'none'}"
            )
            print("[gating]")
            print(
                f"- blocking={','.join(sorted(triggered_failure_categories)) if triggered_failure_categories else 'none'}"
            )
            print(
                f"- warning={','.join(sorted(warning_failure_categories)) if warning_failure_categories else 'none'}"
            )
            if gated_categories:
                triggered_labels = ",".join(sorted(triggered_failure_categories)) or "none"
                print(f"- triggered={triggered_labels}")
        for failure in failures:
            print(f"- {failure}")
        return

    print("[sqlite-schema-guard] ok")


def _print_categories(*, as_json: bool, match: str | None = None, report_file: Path | None = None) -> None:
    categories = _category_descriptions(match=match)
    payload = {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "category_list",
        "status": "ok",
        "summary": _build_category_summary(categories=categories, match=match),
        "match": match,
        "categories": categories,
        "category_details": _category_details(categories),
    }
    next_steps = _next_steps_for_category_list(categories=categories, match=match)
    payload["exit_code"] = 0
    payload["next_steps"] = next_steps
    _write_report_file(payload, report_file)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
        return

    print("[sqlite-schema-guard] categories")
    if not categories and match:
        print(f"(no categories matched: {match})")
        _print_next_steps(next_steps)
        return
    for category, description in categories.items():
        print(f"- {category}: {description}")
    _print_next_steps(next_steps)


def _print_category_explanation(category: str, *, as_json: bool, report_file: Path | None = None) -> None:
    category_detail = _category_detail(category)
    next_steps = _next_steps_for_category_explanation(category=category, category_detail=category_detail)
    payload = {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "category_explanation",
        "status": "ok",
        "exit_code": 0,
        "summary": _build_category_explanation_summary(),
        "category": category,
        "description": category_detail["description"],
        "action": category_detail["action"],
        "remediation": category_detail["remediation"],
        "next_steps": next_steps,
    }
    _write_report_file(payload, report_file)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
        return

    print("[sqlite-schema-guard] category")
    print(f"- {category}: {category_detail['description']}")
    print(f"- action={category_detail['action']}")
    print(f"- remediation={category_detail['remediation']}")
    _print_next_steps(next_steps)


def _print_inventory(
    *,
    as_json: bool,
    match: str | None = None,
    usage_kind: str | None = None,
    report_file: Path | None = None,
) -> None:
    inventory = _inventory_entries(match=match, usage_kind=usage_kind)
    next_steps = _next_steps_for_inventory_list(inventory=inventory, match=match, usage_kind=usage_kind)
    payload = {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "inventory_list",
        "status": "ok",
        "exit_code": 0,
        "summary": _build_inventory_summary(inventory=inventory),
        "match": match,
        "inventory_kind": usage_kind,
        "inventory": inventory,
        "next_steps": next_steps,
    }
    _write_report_file(payload, report_file)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
        return

    print("[sqlite-schema-guard] inventory")
    if not inventory:
        print(f"({_empty_inventory_message(match=match, usage_kind=usage_kind)})")
        _print_next_steps(next_steps)
        return
    for relative_path, entry in inventory.items():
        print(f"- {relative_path} [{entry['usage_kind']}]: {entry['description']}")
    _print_next_steps(next_steps)


def _print_cli_error(message: str, *, as_json: bool, report_file: Path | None = None) -> None:
    next_steps = _next_steps_for_usage_error()
    payload = {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "result_kind": "usage_error",
        "status": "error",
        "exit_code": 2,
        "summary": {"exit_code": 2},
        "error": message,
        "next_steps": next_steps,
    }
    _write_report_file(payload, report_file)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
        return

    print("[sqlite-schema-guard] error")
    print(f"- {message}")
    _print_next_steps(next_steps)


def _category_descriptions(*, match: str | None = None) -> dict[str, str]:
    descriptions = {
        category: metadata["description"]
        for category, metadata in FAILURE_CATEGORY_METADATA.items()
    }
    if not match:
        return descriptions

    lowered_match = match.lower()
    return {
        category: description
        for category, description in descriptions.items()
        if lowered_match in category.lower()
        or lowered_match in description.lower()
        or lowered_match in FAILURE_CATEGORY_METADATA[category]["keywords"].lower()
    }


def _argv_requests_json(argv: Sequence[str]) -> bool:
    return "--json" in argv


def _argv_report_file(argv: Sequence[str]) -> Path | None:
    for index, value in enumerate(argv):
        if value == "--report-file" and index + 1 < len(argv):
            return Path(argv[index + 1])
        if value.startswith("--report-file="):
            return Path(value.split("=", 1)[1])
    return None


def _write_report_file(payload: dict[str, object], report_file: Path | None) -> None:
    if report_file is None:
        return
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _print_next_steps(next_steps: Sequence[dict[str, object]]) -> None:
    if not next_steps:
        return
    print("[next-steps]")
    for step in next_steps:
        detail = str(step["detail"])
        code = str(step["code"])
        print(f"- {code}: {detail}")


def _build_audit_summary(
    *,
    failures: list[str],
    failure_categories: dict[str, int],
    blocking_failure_categories: dict[str, int],
    warning_failure_categories: dict[str, int],
) -> dict[str, object]:
    return {
        "inventory_entry_count": len(SQLITE_CONNECT_INVENTORY),
        "inventory_entries_by_kind": _inventory_kind_counts(_inventory_entries()),
        "managed_module_count": len(MANAGED_MODULES),
        "source_root_count": len(SOURCE_ROOTS),
        "total_failures": len(failures),
        "failure_category_count": len(failure_categories),
        "blocking_failure_count": sum(blocking_failure_categories.values()),
        "warning_failure_count": sum(warning_failure_categories.values()),
    }


def _build_category_summary(*, categories: dict[str, str], match: str | None) -> dict[str, object]:
    return {
        "known_category_count": len(FAILURE_CATEGORY_METADATA),
        "matched_category_count": len(categories),
        "match_applied": match is not None,
    }


def _build_category_explanation_summary() -> dict[str, object]:
    return {
        "known_category_count": len(FAILURE_CATEGORY_METADATA),
    }


def _build_inventory_summary(*, inventory: dict[str, dict[str, str]]) -> dict[str, object]:
    return {
        "inventory_entry_count": len(SQLITE_CONNECT_INVENTORY),
        "matched_inventory_entry_count": len(inventory),
        "inventory_entries_by_kind": _inventory_kind_counts(_inventory_entries()),
        "matched_inventory_entries_by_kind": _inventory_kind_counts(inventory),
    }


def _inventory_kind_counts(inventory: dict[str, dict[str, str]]) -> dict[str, int]:
    counts = Counter(entry["usage_kind"] for entry in inventory.values())
    return {
        kind: counts.get(kind, 0)
        for kind in INVENTORY_USAGE_KIND_CHOICES
    }


def _category_detail(category: str) -> dict[str, str]:
    metadata = FAILURE_CATEGORY_METADATA[category]
    return {
        "description": metadata["description"],
        "action": metadata["action"],
        "remediation": metadata["remediation"],
    }


def _category_details(categories: dict[str, str]) -> dict[str, dict[str, str]]:
    return {
        category: {
            "action": FAILURE_CATEGORY_METADATA[category]["action"],
            "remediation": FAILURE_CATEGORY_METADATA[category]["remediation"],
        }
        for category in categories
    }


def _remediation_hints(categories: Sequence[str]) -> dict[str, dict[str, str]]:
    return {
        category: {
            "action": FAILURE_CATEGORY_METADATA[category]["action"],
            "remediation": FAILURE_CATEGORY_METADATA[category]["remediation"],
        }
        for category in categories
    }


def _next_steps_for_audit_result(
    *,
    status: str,
    remediation_hints: dict[str, dict[str, str]],
    blocking_failure_categories: dict[str, int],
    warning_failure_categories: dict[str, int],
) -> list[dict[str, object]]:
    if status == "ok":
        return [
            {
                "code": "clean_guard_state",
                "detail": "当前 schema guard 通过，无需额外处理。",
                "severity": "info",
                "categories": [],
            }
        ]

    next_steps: list[dict[str, object]] = []
    for category, hint in remediation_hints.items():
        severity = "blocking" if category in blocking_failure_categories else "warning"
        count = blocking_failure_categories.get(category, warning_failure_categories.get(category, 0))
        next_steps.append(
            {
                "code": hint["action"],
                "detail": hint["remediation"],
                "severity": severity,
                "categories": [category],
                "failure_count": count,
            }
        )
    return next_steps


def _next_steps_for_category_list(*, categories: dict[str, str], match: str | None) -> list[dict[str, object]]:
    if not categories:
        return [
            {
                "code": "broaden_category_match",
                "detail": "当前 match 没命中任何 category，可放宽 --match 或直接省略它重新查看全量列表。",
                "severity": "info",
                "categories": [],
            }
        ]
    return [
        {
            "code": "inspect_category_details",
            "detail": "对目标 category 运行 --explain-category，可查看 action 和 remediation。",
            "severity": "info",
            "categories": sorted(categories),
            "match_applied": match is not None,
        }
    ]


def _next_steps_for_category_explanation(
    *,
    category: str,
    category_detail: dict[str, str],
) -> list[dict[str, object]]:
    return [
        {
            "code": category_detail["action"],
            "detail": category_detail["remediation"],
            "severity": "action",
            "categories": [category],
        }
    ]


def _next_steps_for_inventory_list(
    *,
    inventory: dict[str, dict[str, str]],
    match: str | None,
    usage_kind: str | None,
) -> list[dict[str, object]]:
    if not inventory:
        return [
            {
                "code": "broaden_inventory_match",
                "detail": "当前 inventory 过滤条件没有命中条目，可放宽 --match 或调整 --inventory-kind。",
                "severity": "info",
                "inventory_kind": usage_kind,
                "match_applied": match is not None,
            }
        ]
    return [
        {
            "code": "review_inventory_scope",
            "detail": "确认这些 inventory 条目仍然是实际的 sqlite 入口，并在新增 connect 时同步更新 inventory。",
            "severity": "info",
            "inventory_kind": usage_kind,
            "matched_entry_count": len(inventory),
        }
    ]


def _next_steps_for_usage_error() -> list[dict[str, object]]:
    return [
        {
            "code": "fix_cli_arguments",
            "detail": "修正命令行参数组合后重新运行；可先用 --list-categories 或 --list-inventory 检查可用输入。",
            "severity": "action",
        }
    ]


def _inventory_entries(*, match: str | None = None, usage_kind: str | None = None) -> dict[str, dict[str, str]]:
    entries = {
        relative_path: {
            "usage_kind": inventory_usage_kind,
            "description": description,
        }
        for relative_path, (inventory_usage_kind, description) in sorted(SQLITE_CONNECT_INVENTORY.items())
        if usage_kind in (None, inventory_usage_kind)
    }
    if not match:
        return entries

    lowered_match = match.lower()
    return {
        relative_path: entry
        for relative_path, entry in entries.items()
        if lowered_match in relative_path.lower()
        or lowered_match in entry["usage_kind"].lower()
        or lowered_match in entry["description"].lower()
    }


def _empty_inventory_message(*, match: str | None = None, usage_kind: str | None = None) -> str:
    filters: list[str] = []
    if usage_kind:
        filters.append(f"kind={usage_kind}")
    if match:
        filters.append(f"match={match}")
    if not filters:
        return "no inventory entries"
    return f"no inventory entries matched: {', '.join(filters)}"


def _summarize_failure_categories(failures: list[str]) -> dict[str, int]:
    counts = Counter(_classify_failure(failure) for failure in failures)
    return dict(sorted(counts.items()))


def _split_failure_categories(
    failure_categories: dict[str, int],
    *,
    strict: bool,
    fail_on_categories: list[str],
    warn_on_categories: list[str],
) -> tuple[dict[str, int], dict[str, int]]:
    if not failure_categories:
        return {}, {}
    if strict:
        return dict(failure_categories), {}
    if fail_on_categories:
        blocking = {
            category: failure_categories[category]
            for category in fail_on_categories
            if failure_categories.get(category, 0) > 0
        }
        warning = {
            category: count
            for category, count in failure_categories.items()
            if category not in blocking
        }
        return dict(sorted(blocking.items())), dict(sorted(warning.items()))
    if warn_on_categories:
        warning = {
            category: failure_categories[category]
            for category in warn_on_categories
            if failure_categories.get(category, 0) > 0
        }
        blocking = {
            category: count
            for category, count in failure_categories.items()
            if category not in warning
        }
        return dict(sorted(blocking.items())), dict(sorted(warning.items()))
    return dict(failure_categories), {}


def _build_policy_summary(
    *,
    strict: bool,
    fail_on_categories: list[str],
    warn_on_categories: list[str],
    blocking_failure_categories: dict[str, int],
    warning_failure_categories: dict[str, int],
) -> dict[str, object]:
    return {
        "strict": strict,
        "fail_on_categories": fail_on_categories,
        "warn_on_categories": warn_on_categories,
        "blocking_failure_categories": blocking_failure_categories,
        "warning_failure_categories": warning_failure_categories,
    }


def _status_label(failures: list[str], exit_code: int) -> str:
    if not failures:
        return "ok"
    return "failed" if exit_code else "warning"


def _classify_failure(failure: str) -> str:
    if failure.startswith("sqlite inventory references missing file:"):
        return "missing_inventory_file"
    if ": sqlite3.connect usage is not declared in sqlite schema inventory" in failure:
        return "untracked_sqlite_connect"
    if ": schema DDL is only allowed in declared schema roots" in failure:
        return "rogue_schema_ddl"
    if ": duplicate schema helper definitions:" in failure:
        return "duplicate_schema_helper"
    if failure.startswith("missing managed sqlite schema module:"):
        return "missing_schema_root_module"
    if ": missing shared sqlite schema imports:" in failure:
        return "missing_shared_import"
    if ": schema_root inventory entry must open sqlite3 connections directly" in failure:
        return "schema_root_missing_connect"
    if ": schema_root inventory entry must define schema DDL locally" in failure:
        return "schema_root_missing_ddl"
    return "other"


def _iter_python_files(repo_root: Path, source_roots: tuple[str, ...]) -> list[Path]:
    files: list[Path] = []
    for source_root in source_roots:
        root_path = repo_root / source_root
        if not root_path.exists():
            continue
        files.extend(sorted(root_path.rglob("*.py")))
    return files


def _parse_python_file(file_path: Path) -> ast.AST:
    return ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))


def _collect_shared_import_names(tree: ast.AST) -> set[str]:
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in {
            "services.sqlite_schema",
            "services.spine.schema_lifecycle",
        }:
            imported_names.update(alias.name for alias in node.names)
    return imported_names


def _collect_defined_helper_names(tree: ast.AST) -> set[str]:
    helper_names: set[str] = set()
    for node in getattr(tree, "body", []):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in FORBIDDEN_HELPER_DEFINITIONS:
                helper_names.add(node.name)
    return helper_names


def _uses_sqlite_connect(tree: ast.AST) -> bool:
    sqlite_module_aliases, sqlite_connect_names = _collect_sqlite_connect_symbols(tree)
    delegated_connect_names = _collect_delegated_connect_symbols(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if _is_sqlite_connect_call(
                node.func,
                sqlite_module_aliases=sqlite_module_aliases,
                sqlite_connect_names=sqlite_connect_names,
            ):
                return True
            if _is_delegated_connect_call(node.func, delegated_connect_names):
                return True
    return False


def _collect_sqlite_connect_symbols(tree: ast.AST) -> tuple[set[str], set[str]]:
    sqlite_module_aliases: set[str] = set()
    sqlite_connect_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "sqlite3":
                    sqlite_module_aliases.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "sqlite3":
            for alias in node.names:
                if alias.name == "connect":
                    sqlite_connect_names.add(alias.asname or alias.name)

    return sqlite_module_aliases, sqlite_connect_names


_KNOWN_CONNECT_HELPERS = frozenset({"connect_sqlite", "connect_fact_db", "connect_world_intelligence_db"})


def _collect_delegated_connect_symbols(tree: ast.AST) -> set[str]:
    """Collect locally imported names that delegate to a known connection helper."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in _KNOWN_CONNECT_HELPERS:
                    names.add(alias.asname or alias.name)
    return names


def _is_delegated_connect_call(node: ast.AST, delegated_names: set[str]) -> bool:
    return isinstance(node, ast.Name) and node.id in delegated_names


def _is_sqlite_connect_call(
    node: ast.AST,
    *,
    sqlite_module_aliases: set[str],
    sqlite_connect_names: set[str],
) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "connect"
        and isinstance(node.value, ast.Name)
        and node.value.id in sqlite_module_aliases
    ) or (isinstance(node, ast.Name) and node.id in sqlite_connect_names)


def _uses_schema_ddl(file_text: str) -> bool:
    return SCHEMA_DDL_PATTERN.search(file_text) is not None


if __name__ == "__main__":
    raise SystemExit(main())

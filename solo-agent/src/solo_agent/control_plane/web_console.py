"""Static web operator console exporter for the control plane."""

from __future__ import annotations

import argparse
from datetime import datetime
from html import escape
import json
from pathlib import Path
import sqlite3

from solo_agent.control_plane.catalog import build_about_payload, build_tool_catalog
from solo_agent.control_plane.read_models import (
    control_plane_batch_governance_data,
    control_plane_operator_actions_data,
    control_plane_operator_gate_data,
    taskforge_dashboard_data,
    taskforge_inbox_data,
)
from solo_agent.control_plane.session_scope import (
    add_session_scope_arguments,
    build_operator_trigger_bundle,
    default_artifact_root,
    resolve_fact_db_path,
    resolve_session_scope_args,
)
from solo_agent.core.config import load_runtime_config


WEB_COCKPIT_NAME = "web_operator"
WEB_CAPABILITY_PROFILE = "primary_operator"
WEB_PRINCIPAL_ID = "web-operator"


def build_web_operator_snapshot(
    *,
    runtime_config: dict | None = None,
    principal_id: str = WEB_PRINCIPAL_ID,
    capability_profile: str = WEB_CAPABILITY_PROFILE,
    cockpit_name: str = WEB_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 8,
    max_gap_hours: int = 28,
    about_builder=None,
    catalog_builder=None,
    dashboard_handler=None,
    inbox_handler=None,
    governance_handler=None,
    actions_handler=None,
    gate_handler=None,
    trigger_source: str = "cli",
) -> dict:
    """Build the read-mostly snapshot used by the static web console."""
    config = runtime_config or load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法构造 Web operator console")
    artifact_root = default_artifact_root(fact_db_path)
    generated_at = datetime.now().astimezone().isoformat()
    scope = {
        "principal_id": str(principal_id or "").strip() or WEB_PRINCIPAL_ID,
        "capability_profile": str(capability_profile or "").strip() or WEB_CAPABILITY_PROFILE,
        "cockpit_name": str(cockpit_name or "").strip() or WEB_COCKPIT_NAME,
        "session_id": str(session_id or "").strip() or f"{WEB_COCKPIT_NAME}:{str(principal_id or '').strip() or WEB_PRINCIPAL_ID}",
    }
    normalized_limit = max(int(limit or 8), 1)
    resolved_about_builder = about_builder or build_about_payload
    resolved_catalog_builder = catalog_builder or build_tool_catalog
    about_payload = resolved_about_builder(
        fact_db_path=fact_db_path,
        artifact_root=artifact_root,
        **scope,
    )
    catalog_payload = resolved_catalog_builder(**scope)
    dashboard_payload = taskforge_dashboard_data(
        fact_db_path,
        limit=normalized_limit,
        since_days=7,
        dashboard_handler=dashboard_handler,
    )
    inbox_payload = taskforge_inbox_data(
        fact_db_path,
        limit=normalized_limit,
        inbox_handler=inbox_handler,
    )
    operator_actions_payload = control_plane_operator_actions_data(
        runtime_config=config,
        limit=normalized_limit,
        actions_handler=actions_handler,
    )
    batch_governance_payload = control_plane_batch_governance_data(
        runtime_config=config,
        limit=normalized_limit,
        lease_warning_minutes=30,
        governance_handler=governance_handler,
    )
    gate_payload = control_plane_operator_gate_data(
        runtime_config=config,
        profile="metadata-only",
        max_gap_hours=max(int(max_gap_hours or 28), 1),
        **scope,
        gate_handler=gate_handler,
    )
    operator_trigger = build_operator_trigger_bundle(
        fact_db_path=fact_db_path,
        trigger_source=trigger_source,
        trigger_profile="control-plane-web-console",
        triggered_at=generated_at,
        max_gap_hours=max(int(max_gap_hours or 28), 1),
        override_flags=[f"limit={normalized_limit}", "write_mode=static_export"],
        **scope,
    )
    return {
        "status": "ok",
        "generated_at": generated_at,
        "session_scope": scope,
        "operator_trigger": operator_trigger,
        "about": about_payload,
        "catalog": catalog_payload,
        "taskforge_dashboard": dashboard_payload,
        "taskforge_inbox": inbox_payload,
        "batch_governance": batch_governance_payload,
        "operator_actions": operator_actions_payload,
        "gate": gate_payload,
    }


def write_web_operator_console(
    *,
    output_dir: str,
    runtime_config: dict | None = None,
    principal_id: str = WEB_PRINCIPAL_ID,
    capability_profile: str = WEB_CAPABILITY_PROFILE,
    cockpit_name: str = WEB_COCKPIT_NAME,
    session_id: str = "",
    limit: int = 8,
    max_gap_hours: int = 28,
    about_builder=None,
    catalog_builder=None,
    dashboard_handler=None,
    inbox_handler=None,
    governance_handler=None,
    actions_handler=None,
    gate_handler=None,
    archive_history: bool = True,
    history_limit: int = 30,
    write_latest_aliases: bool = True,
    write_bi_exports: bool = True,
    trigger_source: str = "cli",
) -> dict:
    """Write a static web console bundle to disk."""
    snapshot = build_web_operator_snapshot(
        runtime_config=runtime_config,
        principal_id=principal_id,
        capability_profile=capability_profile,
        cockpit_name=cockpit_name,
        session_id=session_id,
        limit=limit,
        max_gap_hours=max_gap_hours,
        about_builder=about_builder,
        catalog_builder=catalog_builder,
        dashboard_handler=dashboard_handler,
        inbox_handler=inbox_handler,
        governance_handler=governance_handler,
        actions_handler=actions_handler,
        gate_handler=gate_handler,
        trigger_source=trigger_source,
    )
    normalized_output_dir = Path(output_dir).expanduser().resolve()
    normalized_output_dir.mkdir(parents=True, exist_ok=True)
    json_path = normalized_output_dir / "console.json"
    html_path = normalized_output_dir / "index.html"
    manifest_path = normalized_output_dir / "manifest.json"
    latest_path = normalized_output_dir / "latest.json"
    latest_manifest_path = normalized_output_dir / "latest-manifest.json"
    bi_manifest_path = normalized_output_dir / "bi" / "bi-manifest.json"
    snapshot_id = _build_snapshot_id()
    rendered_html = render_web_operator_console_html(snapshot)
    json_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(rendered_html, encoding="utf-8")
    history_json_path = ""
    history_html_path = ""
    if archive_history:
        history_dir = normalized_output_dir / "history"
        history_dir.mkdir(parents=True, exist_ok=True)
        history_json = history_dir / f"{snapshot_id}-console.json"
        history_html = history_dir / f"{snapshot_id}-index.html"
        history_json.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        history_html.write_text(rendered_html, encoding="utf-8")
        history_json_path = str(history_json)
        history_html_path = str(history_html)
    manifest = build_web_operator_manifest(
        snapshot=snapshot,
        snapshot_id=snapshot_id,
        json_path=str(json_path),
        html_path=str(html_path),
        history_json_path=history_json_path,
        history_html_path=history_html_path,
    )
    bi_exports = {}
    if write_bi_exports:
        bi_exports = write_web_operator_bi_exports(
            snapshot=snapshot,
            output_dir=str(normalized_output_dir),
            snapshot_id=snapshot_id,
        )
        manifest["files"]["bi_manifest"] = str(bi_exports.get("bi_manifest_path", "") or "")
        manifest["files"]["bi_overview"] = str(bi_exports.get("overview_path", "") or "")
        manifest["files"]["bi_lane_summaries"] = str(bi_exports.get("lane_summaries_path", "") or "")
        manifest["files"]["bi_inbox_items"] = str(bi_exports.get("inbox_items_path", "") or "")
        manifest["files"]["bi_recommended_tools"] = str(bi_exports.get("recommended_tools_path", "") or "")
        manifest["files"]["bi_schema"] = str(bi_exports.get("schema_path", "") or "")
        manifest["files"]["bi_connector_pack"] = str(bi_exports.get("connector_pack_path", "") or "")
        manifest["files"]["bi_duckdb_sql"] = str(bi_exports.get("duckdb_sql_path", "") or "")
        manifest["files"]["bi_sqlite_db"] = str(bi_exports.get("sqlite_db_path", "") or "")
        manifest["files"]["bi_sqlite_sql"] = str(bi_exports.get("sqlite_sql_path", "") or "")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if write_latest_aliases:
        latest_payload = build_web_operator_latest_pointer(
            manifest=manifest,
            output_dir=str(normalized_output_dir),
        )
        latest_path.write_text(json.dumps(latest_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        latest_manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if archive_history:
        _prune_web_operator_history(
            output_dir=normalized_output_dir,
            history_limit=max(int(history_limit or 0), 0),
        )
    return {
        "status": "ok",
        "output_dir": str(normalized_output_dir),
        "json_path": str(json_path),
        "html_path": str(html_path),
        "manifest_path": str(manifest_path),
        "latest_path": str(latest_path if write_latest_aliases else ""),
        "latest_manifest_path": str(latest_manifest_path if write_latest_aliases else ""),
        "bi_manifest_path": str(bi_manifest_path if write_bi_exports else ""),
        "history_json_path": history_json_path,
        "history_html_path": history_html_path,
        "snapshot": snapshot,
        "manifest": manifest,
        "bi_exports": bi_exports,
    }


def render_web_operator_console_html(snapshot: dict) -> str:
    """Render one lightweight static console page."""
    about = dict(snapshot.get("about", {}) or {})
    dashboard = dict(snapshot.get("taskforge_dashboard", {}) or {})
    inbox = dict(snapshot.get("taskforge_inbox", {}) or {})
    batch_governance = dict(snapshot.get("batch_governance", {}) or {})
    actions = dict(snapshot.get("operator_actions", {}) or {})
    gate = dict(snapshot.get("gate", {}) or {})
    session = dict((about.get("active_session") or {}).get("session", {}) or {})
    principal = dict((about.get("active_session") or {}).get("principal", {}) or {})
    drift_alerts = list(dashboard.get("drift_alerts", []) or [])
    inbox_items = list(inbox.get("items", []) or [])
    recommended_tools = list(actions.get("recommended_tools", []) or [])
    summary = dict(actions.get("summary", {}) or {})
    governance_summary = dict(batch_governance.get("summary", {}) or {})
    focus_lane = dict(batch_governance.get("recommended_focus_lane", {}) or {})
    gate_summary = dict((gate.get("summary") or {}) or {})
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Solo-Infra Web Operator Console</title>
  <style>
    :root {{
      --bg: #f4efe7;
      --panel: #fffaf1;
      --ink: #1d2a34;
      --muted: #5a6a74;
      --accent: #0f766e;
      --line: #d7d0c5;
      --warn: #b45309;
    }}
    body {{
      margin: 0;
      font-family: Georgia, "Times New Roman", serif;
      background: radial-gradient(circle at top, #fff6df 0%, var(--bg) 55%, #e8efe8 100%);
      color: var(--ink);
    }}
    main {{
      max-width: 1080px;
      margin: 0 auto;
      padding: 32px 20px 56px;
    }}
    .hero {{
      padding: 24px;
      border: 1px solid var(--line);
      background: linear-gradient(135deg, rgba(255,250,241,.94), rgba(240,248,247,.94));
      border-radius: 22px;
      box-shadow: 0 18px 50px rgba(29,42,52,.08);
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
      gap: 16px;
      margin-top: 18px;
    }}
    section {{
      margin-top: 18px;
      padding: 20px;
      border-radius: 18px;
      border: 1px solid var(--line);
      background: rgba(255,250,241,.92);
    }}
    h1, h2 {{
      margin: 0 0 10px;
      font-weight: 700;
    }}
    p {{
      margin: 0 0 8px;
      color: var(--muted);
    }}
    .metric {{
      font-size: 28px;
      color: var(--accent);
      margin-bottom: 6px;
    }}
    ul {{
      margin: 10px 0 0;
      padding-left: 18px;
    }}
    li {{
      margin: 6px 0;
    }}
    .pill {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      border: 1px solid var(--line);
      margin-right: 8px;
      color: var(--muted);
    }}
    .warning {{
      color: var(--warn);
    }}
    code {{
      font-family: "SFMono-Regular", Menlo, monospace;
      font-size: 0.92em;
    }}
  </style>
</head>
<body>
  <main>
    <div class="hero">
      <h1>Solo-Infra Web Operator Console</h1>
      <p>cockpit=<span class="pill">{escape(str(session.get("cockpit_name", WEB_COCKPIT_NAME)))}</span>profile=<span class="pill">{escape(str(principal.get("capability_profile", WEB_CAPABILITY_PROFILE)))}</span>principal=<span class="pill">{escape(str(principal.get("principal_id", WEB_PRINCIPAL_ID)))}</span></p>
      <p>gate={escape(str(gate_summary.get("overall_status", gate.get("status", "unknown"))))} | tool_count={escape(str(about.get("tool_count", 0)))} | session_id=<code>{escape(str(session.get("session_id", "")))}</code></p>
    </div>
    <div class="grid">
      <section>
        <h2>Gate</h2>
        <div class="metric">{escape(str(gate_summary.get("overall_status", gate.get("status", "unknown"))))}</div>
        <p>checks={escape(str(gate_summary.get("check_status", "unknown")))} | handshake={escape(str(gate_summary.get("handshake_status", "n/a")))}</p>
      </section>
      <section>
        <h2>Dashboard</h2>
        <div class="metric">{escape(str(len(drift_alerts)))}</div>
        <p>drift alerts in recent task review</p>
      </section>
      <section>
        <h2>Inbox</h2>
        <div class="metric">{escape(str(len(inbox_items)))}</div>
        <p>visible TaskForge inbox items</p>
      </section>
      <section>
        <h2>Write Queue</h2>
        <div class="metric">{escape(str(summary.get("pending_approval_count", 0)))}</div>
        <p>pending approvals | active leases {escape(str(summary.get("active_lease_count", 0)))} | recovery {escape(str(summary.get("recovery_required_count", 0)))}</p>
      </section>
      <section>
        <h2>Lane Focus</h2>
        <div class="metric">{escape(str(focus_lane.get("lane", "idle") or "idle"))}</div>
        <p>expiring leases {escape(str(governance_summary.get("expiring_lease_count", 0)))} | lane count {escape(str(governance_summary.get("lane_count", 0)))}</p>
      </section>
    </div>
    <section>
      <h2>Recommended Tools</h2>
      <ul>
        {"".join(f"<li><code>{escape(str(tool_name))}</code></li>" for tool_name in recommended_tools[:6]) or "<li>当前无额外 write 动作建议</li>"}
      </ul>
    </section>
    <section>
      <h2>Drift Alerts</h2>
      <ul>
        {"".join(f"<li class='warning'>{escape(str(item))}</li>" for item in drift_alerts[:8]) or "<li>当前未发现 drift alert</li>"}
      </ul>
    </section>
    <section>
      <h2>Inbox Preview</h2>
      <ul>
        {"".join(f"<li>[{escape(str(item.get('priority', '')))}] {escape(str(item.get('title', '')))}</li>" for item in inbox_items[:8]) or "<li>当前 inbox 为空</li>"}
      </ul>
    </section>
    <section>
      <h2>Batch Governance</h2>
      <ul>
        {"".join(f"<li>{escape(str(item.get('lane', '')))} | pending {escape(str(item.get('pending_approval_count', 0)))} | active {escape(str(item.get('active_lease_count', 0)))} | recovery {escape(str(item.get('recovery_required_count', 0)))} | next <code>{escape(str(item.get('tool_name', '')))}</code></li>" for item in list(batch_governance.get('lane_summaries', []) or [])[:8]) or "<li>当前没有 bounded write lane backlog</li>"}
      </ul>
    </section>
  </main>
</body>
</html>"""


def build_web_operator_manifest(
    *,
    snapshot: dict,
    snapshot_id: str,
    json_path: str,
    html_path: str,
    history_json_path: str,
    history_html_path: str,
) -> dict:
    """Build one static export manifest for BI/static-host consumption."""
    about = dict(snapshot.get("about", {}) or {})
    actions = dict(snapshot.get("operator_actions", {}) or {})
    batch_governance = dict(snapshot.get("batch_governance", {}) or {})
    gate = dict(snapshot.get("gate", {}) or {})
    return {
        "status": "ok",
        "contract_name": "control_plane_web_console_publish_manifest_v1",
        "snapshot_id": snapshot_id,
        "generated_at": str(snapshot.get("generated_at", "") or datetime.now().astimezone().isoformat()),
        "publish_mode": "static_export",
        "session_scope": dict(snapshot.get("session_scope", {}) or {}),
        "operator_trigger": dict(snapshot.get("operator_trigger", {}) or {}),
        "tool_count": int(about.get("tool_count", 0) or 0),
        "focus_lane": dict(batch_governance.get("recommended_focus_lane", {}) or {}),
        "queue_summary": dict(actions.get("summary", {}) or {}),
        "batch_summary": dict(batch_governance.get("summary", {}) or {}),
        "gate_summary": dict(gate.get("summary", {}) or {}),
        "consumer_surfaces": ["static_host", "bi", "operator_read_only"],
        "files": {
            "console_json": str(json_path),
            "console_html": str(html_path),
            "history_json": str(history_json_path or ""),
            "history_html": str(history_html_path or ""),
        },
    }


def build_web_operator_latest_pointer(*, manifest: dict, output_dir: str) -> dict:
    """Build a stable latest pointer for static hosts and BI consumers."""
    files = dict(manifest.get("files", {}) or {})
    normalized_output_dir = Path(output_dir).expanduser().resolve()
    return {
        "status": "ok",
        "contract_name": "control_plane_web_console_latest_pointer_v1",
        "snapshot_id": str(manifest.get("snapshot_id", "") or ""),
        "generated_at": str(manifest.get("generated_at", "") or ""),
        "publish_mode": str(manifest.get("publish_mode", "") or "static_export"),
        "consumer_surfaces": list(manifest.get("consumer_surfaces", []) or []),
        "output_dir": str(normalized_output_dir),
        "manifest_path": str(normalized_output_dir / "manifest.json"),
        "latest_manifest_path": str(normalized_output_dir / "latest-manifest.json"),
        "console_json_path": str(files.get("console_json", "") or ""),
        "console_html_path": str(files.get("console_html", "") or ""),
        "bi_manifest_path": str(files.get("bi_manifest", "") or ""),
        "history_json_path": str(files.get("history_json", "") or ""),
        "history_html_path": str(files.get("history_html", "") or ""),
        "gate_summary": dict(manifest.get("gate_summary", {}) or {}),
        "focus_lane": dict(manifest.get("focus_lane", {}) or {}),
        "queue_summary": dict(manifest.get("queue_summary", {}) or {}),
        "operator_trigger": dict(manifest.get("operator_trigger", {}) or {}),
    }


def write_web_operator_bi_exports(*, snapshot: dict, output_dir: str, snapshot_id: str) -> dict:
    """Write flattened BI-oriented exports alongside the console bundle."""
    normalized_output_dir = Path(output_dir).expanduser().resolve()
    bi_dir = normalized_output_dir / "bi"
    bi_dir.mkdir(parents=True, exist_ok=True)
    overview_path = bi_dir / "overview.json"
    lane_summaries_path = bi_dir / "lane-summaries.json"
    inbox_items_path = bi_dir / "inbox-items.json"
    recommended_tools_path = bi_dir / "recommended-tools.json"
    schema_path = bi_dir / "schema.json"
    connector_pack_path = bi_dir / "connector-pack.json"
    duckdb_sql_path = bi_dir / "queries.duckdb.sql"
    sqlite_db_path = bi_dir / "control-plane-bi.sqlite"
    sqlite_sql_path = bi_dir / "queries.sqlite.sql"
    bi_manifest_path = bi_dir / "bi-manifest.json"
    overview = build_web_operator_bi_overview(snapshot=snapshot, snapshot_id=snapshot_id)
    lane_summaries = build_web_operator_bi_lane_summaries(snapshot=snapshot, snapshot_id=snapshot_id)
    inbox_items = build_web_operator_bi_inbox_items(snapshot=snapshot, snapshot_id=snapshot_id)
    recommended_tools = build_web_operator_bi_recommended_tools(snapshot=snapshot, snapshot_id=snapshot_id)
    overview_path.write_text(json.dumps(overview, ensure_ascii=False, indent=2), encoding="utf-8")
    lane_summaries_path.write_text(json.dumps(lane_summaries, ensure_ascii=False, indent=2), encoding="utf-8")
    inbox_items_path.write_text(json.dumps(inbox_items, ensure_ascii=False, indent=2), encoding="utf-8")
    recommended_tools_path.write_text(json.dumps(recommended_tools, ensure_ascii=False, indent=2), encoding="utf-8")
    schema = build_web_operator_bi_schema(snapshot=snapshot, snapshot_id=snapshot_id)
    schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    connector_pack = build_web_operator_bi_connector_pack(
        snapshot=snapshot,
        snapshot_id=snapshot_id,
        overview_path=str(overview_path),
        lane_summaries_path=str(lane_summaries_path),
        inbox_items_path=str(inbox_items_path),
        recommended_tools_path=str(recommended_tools_path),
        schema_path=str(schema_path),
    )
    connector_pack_path.write_text(json.dumps(connector_pack, ensure_ascii=False, indent=2), encoding="utf-8")
    duckdb_sql_path.write_text(build_web_operator_duckdb_queries(connector_pack=connector_pack), encoding="utf-8")
    write_web_operator_bi_sqlite_pack(
        sqlite_db_path=sqlite_db_path,
        overview=overview,
        lane_summaries=lane_summaries,
        inbox_items=inbox_items,
        recommended_tools=recommended_tools,
    )
    sqlite_sql_path.write_text(build_web_operator_sqlite_queries(), encoding="utf-8")
    bi_manifest = {
        "status": "ok",
        "contract_name": "control_plane_web_console_bi_exports_v1",
        "snapshot_id": snapshot_id,
        "generated_at": str(snapshot.get("generated_at", "") or ""),
        "operator_trigger": dict(snapshot.get("operator_trigger", {}) or {}),
        "files": {
            "overview": str(overview_path),
            "lane_summaries": str(lane_summaries_path),
            "inbox_items": str(inbox_items_path),
            "recommended_tools": str(recommended_tools_path),
            "schema": str(schema_path),
            "connector_pack": str(connector_pack_path),
            "duckdb_sql": str(duckdb_sql_path),
            "sqlite_db": str(sqlite_db_path),
            "sqlite_sql": str(sqlite_sql_path),
        },
    }
    bi_manifest_path.write_text(json.dumps(bi_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "overview_path": str(overview_path),
        "lane_summaries_path": str(lane_summaries_path),
        "inbox_items_path": str(inbox_items_path),
        "recommended_tools_path": str(recommended_tools_path),
        "schema_path": str(schema_path),
        "connector_pack_path": str(connector_pack_path),
        "duckdb_sql_path": str(duckdb_sql_path),
        "sqlite_db_path": str(sqlite_db_path),
        "sqlite_sql_path": str(sqlite_sql_path),
        "bi_manifest_path": str(bi_manifest_path),
    }


def build_web_operator_bi_overview(*, snapshot: dict, snapshot_id: str) -> dict:
    """Build one flattened overview row for BI consumers."""
    about = dict(snapshot.get("about", {}) or {})
    actions = dict(snapshot.get("operator_actions", {}) or {})
    batch_governance = dict(snapshot.get("batch_governance", {}) or {})
    gate = dict(snapshot.get("gate", {}) or {})
    return {
        "status": "ok",
        "snapshot_id": snapshot_id,
        "generated_at": str(snapshot.get("generated_at", "") or ""),
        "tool_count": int(about.get("tool_count", 0) or 0),
        "gate_overall_status": str(dict(gate.get("summary", {}) or {}).get("overall_status", gate.get("status", "")) or ""),
        "gate_health_status": str(dict(gate.get("summary", {}) or {}).get("health_status", "") or ""),
        "focus_lane": str(dict(batch_governance.get("recommended_focus_lane", {}) or {}).get("lane", "") or ""),
        "focus_tool": str(dict(batch_governance.get("recommended_focus_lane", {}) or {}).get("tool_name", "") or ""),
        "pending_approval_count": int(dict(actions.get("summary", {}) or {}).get("pending_approval_count", 0) or 0),
        "active_lease_count": int(dict(actions.get("summary", {}) or {}).get("active_lease_count", 0) or 0),
        "recovery_required_count": int(dict(actions.get("summary", {}) or {}).get("recovery_required_count", 0) or 0),
        "inbox_visible_count": len(list(dict(snapshot.get("taskforge_inbox", {}) or {}).get("items", []) or [])),
        "drift_alert_count": len(list(dict(snapshot.get("taskforge_dashboard", {}) or {}).get("drift_alerts", []) or [])),
    }


def build_web_operator_bi_lane_summaries(*, snapshot: dict, snapshot_id: str) -> list[dict]:
    rows = []
    for index, item in enumerate(list(dict(snapshot.get("batch_governance", {}) or {}).get("lane_summaries", []) or []), start=1):
        row = dict(item or {})
        row["snapshot_id"] = snapshot_id
        row["generated_at"] = str(snapshot.get("generated_at", "") or "")
        row["row_index"] = index
        rows.append(row)
    return rows


def build_web_operator_bi_inbox_items(*, snapshot: dict, snapshot_id: str) -> list[dict]:
    rows = []
    for index, item in enumerate(list(dict(snapshot.get("taskforge_inbox", {}) or {}).get("items", []) or []), start=1):
        row = dict(item or {})
        row["snapshot_id"] = snapshot_id
        row["generated_at"] = str(snapshot.get("generated_at", "") or "")
        row["row_index"] = index
        rows.append(row)
    return rows


def build_web_operator_bi_recommended_tools(*, snapshot: dict, snapshot_id: str) -> list[dict]:
    rows = []
    for index, tool_name in enumerate(list(dict(snapshot.get("operator_actions", {}) or {}).get("recommended_tools", []) or []), start=1):
        rows.append(
            {
                "snapshot_id": snapshot_id,
                "generated_at": str(snapshot.get("generated_at", "") or ""),
                "row_index": index,
                "tool_name": str(tool_name or ""),
                "focus_lane": str(dict(snapshot.get("batch_governance", {}) or {}).get("recommended_focus_lane", {}).get("lane", "") or ""),
            }
        )
    return rows


def build_web_operator_bi_schema(*, snapshot: dict, snapshot_id: str) -> dict:
    return {
        "status": "ok",
        "contract_name": "control_plane_web_console_bi_schema_v1",
        "snapshot_id": snapshot_id,
        "generated_at": str(snapshot.get("generated_at", "") or ""),
        "operator_trigger": dict(snapshot.get("operator_trigger", {}) or {}),
        "datasets": [
            {
                "dataset": "overview",
                "grain": "single_snapshot",
                "primary_time_field": "generated_at",
                "key_fields": ["snapshot_id"],
                "fields": sorted(build_web_operator_bi_overview(snapshot=snapshot, snapshot_id=snapshot_id).keys()),
            },
            {
                "dataset": "lane_summaries",
                "grain": "one_row_per_lane",
                "primary_time_field": "generated_at",
                "key_fields": ["snapshot_id", "lane"],
                "fields": sorted({key for row in build_web_operator_bi_lane_summaries(snapshot=snapshot, snapshot_id=snapshot_id) for key in row.keys()} or {"snapshot_id", "generated_at", "lane"}),
            },
            {
                "dataset": "inbox_items",
                "grain": "one_row_per_inbox_item",
                "primary_time_field": "generated_at",
                "key_fields": ["snapshot_id", "row_index"],
                "fields": sorted({key for row in build_web_operator_bi_inbox_items(snapshot=snapshot, snapshot_id=snapshot_id) for key in row.keys()} or {"snapshot_id", "generated_at", "row_index"}),
            },
            {
                "dataset": "recommended_tools",
                "grain": "one_row_per_tool",
                "primary_time_field": "generated_at",
                "key_fields": ["snapshot_id", "row_index"],
                "fields": sorted({key for row in build_web_operator_bi_recommended_tools(snapshot=snapshot, snapshot_id=snapshot_id) for key in row.keys()} or {"snapshot_id", "generated_at", "row_index", "tool_name"}),
            },
        ],
    }


def build_web_operator_bi_connector_pack(
    *,
    snapshot: dict,
    snapshot_id: str,
    overview_path: str,
    lane_summaries_path: str,
    inbox_items_path: str,
    recommended_tools_path: str,
    schema_path: str,
) -> dict:
    generated_at = str(snapshot.get("generated_at", "") or "")
    return {
        "status": "ok",
        "contract_name": "control_plane_web_console_bi_connector_pack_v1",
        "snapshot_id": snapshot_id,
        "generated_at": generated_at,
        "publish_mode": "static_export",
        "operator_trigger": dict(snapshot.get("operator_trigger", {}) or {}),
        "datasets": {
            "overview": str(overview_path),
            "lane_summaries": str(lane_summaries_path),
            "inbox_items": str(inbox_items_path),
            "recommended_tools": str(recommended_tools_path),
            "schema": str(schema_path),
        },
        "connectors": [
            {
                "connector": "duckdb",
                "mode": "read_json_auto",
                "purpose": "本地分析或导入 Metabase/SQLite 前的中间层",
                "recommended_entry": "queries.duckdb.sql",
            },
            {
                "connector": "grafana-json-api",
                "mode": "static_json",
                "purpose": "读取 overview / lane_summaries 这类只读面板数据",
                "recommended_dataset": "overview",
            },
            {
                "connector": "metabase",
                "mode": "sqlite_or_json_upload",
                "purpose": "把静态导出作为轻量运营报表输入，而不是交互式控制面",
                "recommended_dataset": "lane_summaries",
            },
        ],
    }


def build_web_operator_duckdb_queries(*, connector_pack: dict) -> str:
    datasets = dict(connector_pack.get("datasets", {}) or {})
    return "\n".join(
        [
            "-- Control-plane static BI connector pack",
            f"SELECT * FROM read_json_auto('{datasets.get('overview', '')}') ;",
            f"SELECT * FROM read_json_auto('{datasets.get('lane_summaries', '')}') ORDER BY recovery_required_count DESC, active_lease_count DESC;",
            f"SELECT * FROM read_json_auto('{datasets.get('inbox_items', '')}') ORDER BY row_index ASC;",
            f"SELECT * FROM read_json_auto('{datasets.get('recommended_tools', '')}') ORDER BY row_index ASC;",
            "",
        ]
    )


def build_web_operator_sqlite_queries() -> str:
    return "\n".join(
        [
            "-- Control-plane BI SQLite pack",
            "SELECT * FROM overview;",
            "SELECT * FROM lane_summaries ORDER BY recovery_required_count DESC, active_lease_count DESC;",
            "SELECT * FROM inbox_items ORDER BY row_index ASC;",
            "SELECT * FROM recommended_tools ORDER BY row_index ASC;",
            "",
        ]
    )


def write_web_operator_bi_sqlite_pack(
    *,
    sqlite_db_path: Path,
    overview: dict,
    lane_summaries: list[dict],
    inbox_items: list[dict],
    recommended_tools: list[dict],
) -> None:
    sqlite_db_path.parent.mkdir(parents=True, exist_ok=True)
    if sqlite_db_path.exists():
        sqlite_db_path.unlink()
    with sqlite3.connect(sqlite_db_path) as conn:
        _write_sqlite_table(conn, "overview", [dict(overview or {})])
        _write_sqlite_table(conn, "lane_summaries", [dict(row or {}) for row in list(lane_summaries or [])])
        _write_sqlite_table(conn, "inbox_items", [dict(row or {}) for row in list(inbox_items or [])])
        _write_sqlite_table(conn, "recommended_tools", [dict(row or {}) for row in list(recommended_tools or [])])


def _write_sqlite_table(conn: sqlite3.Connection, table_name: str, rows: list[dict]) -> None:
    normalized_rows = [_normalize_sqlite_row(dict(row or {})) for row in list(rows or [])]
    columns = sorted({key for row in normalized_rows for key in row.keys()})
    if not columns:
        conn.execute(f"DROP TABLE IF EXISTS {table_name}")
        conn.execute(f"CREATE TABLE {table_name} (__empty TEXT)")
        return
    column_types = {column: _infer_sqlite_column_type(normalized_rows, column) for column in columns}
    conn.execute(f"DROP TABLE IF EXISTS {table_name}")
    conn.execute(
        "CREATE TABLE "
        + table_name
        + " ("
        + ", ".join(f"{column} {column_types[column]}" for column in columns)
        + ")"
    )
    placeholders = ", ".join("?" for _ in columns)
    conn.executemany(
        f"INSERT INTO {table_name} ({', '.join(columns)}) VALUES ({placeholders})",
        [tuple(row.get(column) for column in columns) for row in normalized_rows],
    )


def _normalize_sqlite_row(row: dict) -> dict:
    normalized: dict[str, object] = {}
    for key, value in row.items():
        if isinstance(value, bool):
            normalized[str(key)] = int(value)
        elif isinstance(value, (dict, list)):
            normalized[str(key)] = json.dumps(value, ensure_ascii=False, sort_keys=True)
        else:
            normalized[str(key)] = value
    return normalized


def _infer_sqlite_column_type(rows: list[dict], column: str) -> str:
    for row in rows:
        value = row.get(column)
        if value is None:
            continue
        if isinstance(value, int):
            return "INTEGER"
        if isinstance(value, float):
            return "REAL"
        return "TEXT"
    return "TEXT"


def _prune_web_operator_history(*, output_dir: Path, history_limit: int) -> None:
    if history_limit <= 0:
        return
    history_dir = output_dir / "history"
    if not history_dir.exists():
        return
    console_files = sorted(history_dir.glob("*-console.json"))
    html_files = sorted(history_dir.glob("*-index.html"))
    for stale_file in console_files[:-history_limit]:
        stale_file.unlink(missing_ok=True)
    for stale_file in html_files[:-history_limit]:
        stale_file.unlink(missing_ok=True)


def main() -> None:
    """Write the static web operator console bundle."""
    parser = argparse.ArgumentParser(description="solo-agent control-plane web operator console")
    parser.add_argument("--output-dir", default="", help="静态控制台输出目录；默认写到 control-plane-artifacts/web-console")
    parser.add_argument("--limit", type=int, default=8, help="每个面板最多读取多少条记录")
    parser.add_argument("--max-gap-hours", type=int, default=28, help="gate 允许的最大 legacy briefing gap")
    parser.add_argument("--no-history", action="store_true", help="只写当前 console.json/index.html，不落 history 快照")
    parser.add_argument("--history-limit", type=int, default=30, help="最多保留多少份 history 快照；0 表示不裁剪")
    parser.add_argument("--no-latest-aliases", action="store_true", help="不写 latest.json / latest-manifest.json 稳定指针")
    parser.add_argument("--no-bi-exports", action="store_true", help="不写 BI 扁平 JSON 导出")
    add_session_scope_arguments(
        parser,
        default_principal_id=WEB_PRINCIPAL_ID,
        default_capability_profile=WEB_CAPABILITY_PROFILE,
        default_cockpit_name=WEB_COCKPIT_NAME,
    )
    args = parser.parse_args()
    scope = resolve_session_scope_args(
        args,
        default_principal_id=WEB_PRINCIPAL_ID,
        default_capability_profile=WEB_CAPABILITY_PROFILE,
        default_cockpit_name=WEB_COCKPIT_NAME,
    )
    config = load_runtime_config()
    fact_db_path = resolve_fact_db_path(config)
    if not fact_db_path:
        raise RuntimeError("state.fact_db 未配置，无法写出 Web operator console")
    artifact_root = default_artifact_root(fact_db_path)
    output_dir = str(args.output_dir or "").strip() or str(Path(artifact_root) / "web-console")
    result = write_web_operator_console(
        output_dir=output_dir,
        runtime_config=config,
        limit=args.limit,
        max_gap_hours=args.max_gap_hours,
        archive_history=not args.no_history,
        history_limit=args.history_limit,
        write_latest_aliases=not args.no_latest_aliases,
        write_bi_exports=not args.no_bi_exports,
        **scope,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _build_snapshot_id() -> str:
    return datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")


if __name__ == "__main__":
    main()

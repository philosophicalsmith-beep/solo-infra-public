#!/usr/bin/env bash
#
# Heart Wake/Trigger Contract Runner (D5)
# 
# 本脚本使用统一的 Heart Trigger Contract 执行唤醒/节奏/告警通知：
# - launcher 输入: services.heart.gate_contract.build_health_check_launcher_inputs
# - 健康判定: services.heart.heartbeat.check_heartbeat (使用 cadence contract)
# - 告警通知: services.heart.notify.notify_operator_if_alert (使用 trigger contract)
# - 最终摘要: services.heart.gate_contract.render_health_session_report
#
# 所有 Heart 语义（wake/cadence/trigger/heartbeat/notify/alert/session-report）均基于同一份 contract，
# 确保 cron shell、heartbeat 判定、告警渲染、operator trigger 和最终输出摘要使用统一协议。
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
export SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK="${SOLO_INFRA_ENABLE_SHARED_ENV_FALLBACK:-1}"

if [ ! -x "${ROOT_DIR}/.venv/bin/python" ]; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] missing root runtime: ${ROOT_DIR}/.venv/bin/python" >&2
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] run 'uv sync' at repository root before invoking health check" >&2
  exit 1
fi

PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] using .venv/bin/python for health check" >&2

export PYTHONPATH="${ROOT_DIR}/services/src:${ROOT_DIR}/solo-agent/src${PYTHONPATH:+:${PYTHONPATH}}"

exec "${PYTHON_BIN}" - <<'PY'
import sys
from datetime import datetime, timezone

from services.heart.notify import notify_operator_if_alert
from services.heart.gate_contract import (
    build_health_check_launcher_inputs,
    build_health_session_failure_report,
    render_health_session_report,
)
from solo_agent.core.config import load_runtime_config


def main() -> int:
    try:
        config = load_runtime_config()
        db_path = str(config["state"]["fact_db"])
        telegram_config = dict(config.get("telegram", {}))

        launcher = build_health_check_launcher_inputs(
            triggered_at=datetime.now(timezone.utc).isoformat(),
            db_path=db_path,
            telegram_config=telegram_config,
        )

        result = notify_operator_if_alert(
            trigger_payload=launcher["trigger_payload"],
            cadence_config=launcher["cadence_config"],
        )

        print(render_health_session_report(result))
        return 0
    except Exception as exc:
        failed_report = build_health_session_failure_report(
            checked_at=datetime.now(timezone.utc).isoformat(),
            stage="shell_runner",
            message=str(exc),
            trigger_source="shell_runner",
            trigger_profile="health-check",
        )
        print(render_health_session_report(failed_report), file=sys.stderr)
        return 1


raise SystemExit(main())
PY

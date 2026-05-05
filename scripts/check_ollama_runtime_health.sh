#!/usr/bin/env bash
set -euo pipefail

uid="$(id -u)"
serve_state="$(launchctl print "gui/${uid}/com.ollama.serve" 2>/dev/null || true)"

if [[ "${serve_state}" == *"state = running"* ]]; then
  serve_running="yes"
else
  serve_running="no"
fi

if ps aux | rg '/Applications/Ollama.app/Contents/MacOS/Ollama' | rg -v 'rg ' >/dev/null 2>&1; then
  gui_running="yes"
else
  gui_running="no"
fi

listener_line="$(lsof -nP -iTCP:11434 -sTCP:LISTEN 2>/dev/null | tail -n +2 | head -n 1 || true)"
listener_owner="$(awk '{print $1 ":" $2}' <<<"${listener_line:-}" || true)"
listener_owner="${listener_owner:-none}"

runner_count="$(
  ps aux | rg '/Applications/Ollama.app/Contents/Resources/ollama runner|/usr/local/bin/ollama runner' | rg -v 'rg ' -c || true
)"
runner_count="${runner_count:-0}"

server_log="${HOME}/.ollama/logs/server.log"
app_log="${HOME}/.ollama/logs/app.log"

bind_conflict_count="0"
app_exit_count="0"
recent_shutdown_marker="no"

if [[ -f "${server_log}" ]]; then
  bind_conflict_count="$(tail -n 400 "${server_log}" | rg -c 'bind: address already in use' || true)"
  bind_conflict_count="${bind_conflict_count:-0}"
fi

if [[ -f "${app_log}" ]]; then
  app_exit_count="$(tail -n 400 "${app_log}" | rg -c 'ollama exited' || true)"
  app_exit_count="${app_exit_count:-0}"
  if tail -n 20 "${app_log}" | rg 'shutting down desktop server|shutting down ollama server' >/dev/null 2>&1; then
    recent_shutdown_marker="yes"
  fi
fi

status="ok"
reason="single_control_plane"
warnings=()

if [[ "${serve_running}" == "yes" && "${gui_running}" == "yes" ]]; then
  status="degraded"
  reason="dual_control_plane"
elif [[ "${gui_running}" == "no" && "${serve_running}" == "yes" ]]; then
  reason="single_control_plane_headless"
  if [[ "${bind_conflict_count}" != "0" ]]; then
    warnings+=("historical_bind_conflict")
  fi
  if [[ "${app_exit_count}" != "0" ]]; then
    warnings+=("historical_gui_exit_loop")
  fi
elif [[ "${bind_conflict_count}" != "0" ]]; then
  status="degraded"
  reason="port_bind_conflict"
elif [[ "${app_exit_count}" != "0" ]]; then
  status="degraded"
  reason="gui_background_restart_loop"
fi

warnings_json="[]"
if [[ ${#warnings[@]} -gt 0 ]]; then
  quoted_warnings=()
  for warning in "${warnings[@]}"; do
    quoted_warnings+=("\"${warning}\"")
  done
  warnings_json="[$(IFS=,; echo "${quoted_warnings[*]}")]"
fi

cat <<EOF
{
  "status": "${status}",
  "reason": "${reason}",
  "serve_running": "${serve_running}",
  "gui_running": "${gui_running}",
  "listener_owner": "${listener_owner}",
  "runner_count": ${runner_count},
  "recent_bind_conflict_count": ${bind_conflict_count},
  "recent_gui_exit_count": ${app_exit_count},
  "recent_shutdown_marker": "${recent_shutdown_marker}",
  "warnings": ${warnings_json}
}
EOF

if [[ "${status}" != "ok" ]]; then
  cat <<'EOF' >&2
建议：
1. 只保留一种控制面，不要同时保留 `launchctl` 的 `ollama serve` 和 `Ollama.app` GUI。
2. 如果走 headless 常驻：保留 `com.ollama.serve`，退出 `Ollama.app`。
3. 如果走 GUI 模式：关闭或卸载 `~/Library/LaunchAgents/com.ollama.serve.plist`，不要再跑独立 `serve`。
EOF
  exit 1
fi

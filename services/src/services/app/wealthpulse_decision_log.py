"""WealthPulse 决策日志写入与 Markdown 渲染。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.wealthpulse.store import create_decision


def execute(
    db_path: str,
    *,
    title: str,
    action: str,
    symbol: str = "",
    holding_id: str = "",
    account: str = "",
    rationale: str = "",
    note: str = "",
    refs: list[str] | None = None,
    confidence: str = "medium",
    source: str = "manual",
    human_notes_path: str = "",
    write_artifact: bool = False,
    now: datetime | None = None,
) -> dict:
    """记录决策，并可选写入人类层 Markdown。"""
    current = (now or datetime.now().astimezone()).replace(microsecond=0)
    decision = create_decision(
        db_path,
        title=title,
        action=action,
        symbol=symbol,
        holding_id=holding_id,
        account=account,
        rationale=rationale,
        note=note,
        refs=refs,
        confidence=confidence,
        source=source,
        decided_at=current,
        now=current,
    )
    markdown = render_decision_log(decision)
    result = {
        "decision": decision,
        "markdown": markdown,
    }
    if write_artifact:
        output_path = _write_decision_artifact(
            human_notes_path=human_notes_path or "~/.solo-infra/human/notes",
            decision=decision,
            markdown=markdown,
        )
        result["output_path"] = str(output_path)
    return result


def render_decision_log(decision: dict) -> str:
    """渲染单条决策 Markdown。"""
    lines = [
        f"# Wealth Decision · {decision['title']}",
        "",
        f"- 决策时间：{decision['decided_at']}",
        f"- 动作：{decision['action']}",
        f"- 标的：{decision['symbol'] or '未指定'}",
        f"- 置信度：{decision['confidence']}",
        f"- 状态：{decision['status']}",
    ]
    if decision.get("rationale"):
        lines.extend(["", "## Rationale", "", decision["rationale"]])
    if decision.get("note"):
        lines.extend(["", "## Note", "", decision["note"]])
    if decision.get("links"):
        lines.extend(["", "## References", ""])
        for item in decision["links"]:
            lines.append(f"- {item['to_type']}:{item['to_id']} ({item['relation']})")
    return "\n".join(lines).strip() + "\n"


def _write_decision_artifact(*, human_notes_path: str, decision: dict, markdown: str) -> Path:
    notes_path = Path(human_notes_path).expanduser()
    human_root = notes_path.parent if notes_path.name == "notes" else notes_path
    output_dir = human_root / "decisions" / "wealthpulse"
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{decision['decided_at'][:10]}__{(decision['symbol'] or 'decision').lower()}__{decision['id'][:8]}"
    output_path = output_dir / f"{stem}.md"
    output_path.write_text(markdown, encoding="utf-8")
    return output_path

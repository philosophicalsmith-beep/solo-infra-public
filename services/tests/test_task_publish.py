"""Task publish tests."""

from pathlib import Path

from services.app.task_publish import load_taskforge_artifact_index, write_taskforge_artifact


def test_write_taskforge_artifact_updates_index(tmp_path):
    human_notes = str(tmp_path / "human" / "notes")

    output_path = write_taskforge_artifact(
        human_notes_path=human_notes,
        artifact_type="daily",
        stem="20260401",
        content="# Daily\n",
    )
    index = load_taskforge_artifact_index(human_notes_path=human_notes)

    assert Path(output_path).exists()
    assert index["latest"]["daily"] == "daily/20260401.md"
    assert index["entries"][-1]["artifact_type"] == "daily"

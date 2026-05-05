"""YouTube staging receipt read-model tests."""

import json


def test_list_youtube_receipts_returns_sorted_receipts(tmp_path):
    from knowledge_base.youtube_receipts import list_youtube_receipts

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-20260402-b.json").write_text(
        json.dumps(
            {
                "run_id": "run-20260402-b",
                "imported": 2,
                "skipped": 1,
                "failed": 0,
                "file_count": 3,
                "files": ["b-1.md", "b-2.md", "b-3.md"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (receipts_dir / "run-20260402-a.json").write_text(
        json.dumps(
            {
                "run_id": "run-20260402-a",
                "imported": 1,
                "skipped": 0,
                "failed": 1,
                "file_count": 2,
                "files": ["a-1.md", "a-2.md"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = list_youtube_receipts(str(receipts_dir), limit=10)

    assert result["receipt_count"] == 2
    assert [item["run_id"] for item in result["receipts"]] == ["run-20260402-b", "run-20260402-a"]
    assert result["summary"] == {"imported": 3, "skipped": 1, "failed": 1}


def test_list_youtube_receipts_supports_run_id_filter(tmp_path):
    from knowledge_base.youtube_receipts import list_youtube_receipts

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-focus.json").write_text(
        json.dumps(
            {
                "run_id": "run-focus",
                "imported": 1,
                "skipped": 0,
                "failed": 0,
                "file_count": 1,
                "files": ["focus.md"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (receipts_dir / "run-other.json").write_text(
        json.dumps(
            {
                "run_id": "run-other",
                "imported": 2,
                "skipped": 0,
                "failed": 0,
                "file_count": 2,
                "files": ["other-1.md", "other-2.md"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = list_youtube_receipts(str(receipts_dir), run_id="run-focus")

    assert result["receipt_count"] == 1
    assert result["receipts"][0]["run_id"] == "run-focus"
    assert result["summary"] == {"imported": 1, "skipped": 0, "failed": 0}


def test_list_youtube_receipts_returns_empty_payload_when_dir_missing(tmp_path):
    from knowledge_base.youtube_receipts import list_youtube_receipts

    result = list_youtube_receipts(str(tmp_path / "missing-receipts"))

    assert result == {
        "receipt_count": 0,
        "receipts": [],
        "summary": {"imported": 0, "skipped": 0, "failed": 0},
    }
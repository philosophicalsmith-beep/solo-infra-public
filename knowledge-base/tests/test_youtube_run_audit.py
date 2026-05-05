"""YouTube run audit read-model tests."""


def test_build_youtube_run_audit_reconciles_receipt_with_current_docs(tmp_path):
    from knowledge_base.youtube_run_audit import build_youtube_run_audit

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-youtube-1.json").write_text(
        """
        {
          "run_id": "run-youtube-1",
          "imported": 3,
          "skipped": 1,
          "failed": 0,
          "file_count": 4,
          "files": ["a.md", "b.md", "c.md", "d.md"]
        }
        """.strip(),
        encoding="utf-8",
    )

    result = build_youtube_run_audit(
        receipts_path=str(receipts_dir),
        run_id="run-youtube-1",
        current_documents=[
            {"id": "doc-1", "title": "A", "metadata": {"run_id": "run-youtube-1"}},
            {"id": "doc-2", "title": "B", "metadata": {"run_id": "run-youtube-1"}},
            {"id": "doc-3", "title": "C", "metadata": {"run_id": "run-youtube-1"}},
        ],
    )

    assert result["run_id"] == "run-youtube-1"
    assert result["receipt"]["imported"] == 3
    assert result["current_doc_count"] == 3
    assert result["drift_status"] == "in_sync"
    assert result["summary"] == {
        "imported": 3,
        "skipped": 1,
        "failed": 0,
        "current_docs": 3,
    }


def test_build_youtube_run_audit_flags_drift_when_docs_missing(tmp_path):
    from knowledge_base.youtube_run_audit import build_youtube_run_audit

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-youtube-drift.json").write_text(
        """
        {
          "run_id": "run-youtube-drift",
          "imported": 4,
          "skipped": 0,
          "failed": 0,
          "file_count": 4,
          "files": ["a.md", "b.md", "c.md", "d.md"]
        }
        """.strip(),
        encoding="utf-8",
    )

    result = build_youtube_run_audit(
        receipts_path=str(receipts_dir),
        run_id="run-youtube-drift",
        current_documents=[
            {"id": "doc-1", "title": "A", "metadata": {"run_id": "run-youtube-drift"}},
            {"id": "doc-2", "title": "B", "metadata": {"run_id": "run-youtube-drift"}},
        ],
    )

    assert result["drift_status"] == "drifted"
    assert result["drift"] == {
        "expected_current_docs": 4,
        "actual_current_docs": 2,
        "missing_docs": 2,
        "extra_docs": 0,
    }


def test_build_youtube_run_audit_includes_operator_remediation_hints(tmp_path):
    from knowledge_base.youtube_run_audit import build_youtube_run_audit

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-youtube-remediate.json").write_text(
        """
        {
          "run_id": "run-youtube-remediate",
          "imported": 4,
          "skipped": 0,
          "failed": 1,
          "file_count": 5,
          "files": ["a.md", "b.md", "c.md", "d.md", "e.md"]
        }
        """.strip(),
        encoding="utf-8",
    )

    result = build_youtube_run_audit(
        receipts_path=str(receipts_dir),
        run_id="run-youtube-remediate",
        current_documents=[
            {"id": "doc-1", "title": "A", "metadata": {"run_id": "run-youtube-remediate"}},
            {"id": "doc-2", "title": "B", "metadata": {"run_id": "run-youtube-remediate"}},
        ],
    )

    assert result["severity"] == "critical"
    assert result["primary_issue"] == "missing_docs"
    assert result["priority_score"] > 0
    assert result["remediation_hints"] == [
        "receipt_has_failures: 先检查该 run 的 failed 文件，确认 staging Markdown 是否生成成功。",
        "kb_missing_docs: receipt 显示已 imported 的文档多于当前 KB 文档数，优先重跑 youtube-staging-poll 或检查文档是否被删除。",
    ]


def test_build_youtube_run_audit_returns_missing_when_receipt_absent(tmp_path):
    from knowledge_base.youtube_run_audit import build_youtube_run_audit

    result = build_youtube_run_audit(
        receipts_path=str(tmp_path / "missing-receipts"),
        run_id="run-missing",
        current_documents=[],
    )

    assert result == {
        "run_id": "run-missing",
        "status": "missing_receipt",
        "receipt": None,
        "current_doc_count": 0,
        "documents": [],
        "drift_status": "unknown",
        "drift": None,
        "severity": "critical",
        "primary_issue": "missing_receipt",
        "priority_score": 500,
        "remediation_hints": [
            "missing_receipt: 未找到该 run 的 receipt，先检查 receipts 目录是否保留该 run，或确认 youtube-staging-poll 是否已执行。",
        ],
        "summary": {"imported": 0, "skipped": 0, "failed": 0, "current_docs": 0},
    }


def test_build_youtube_run_audit_can_include_document_preview(tmp_path):
    from knowledge_base.youtube_run_audit import build_youtube_run_audit

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-doc-preview.json").write_text(
        """
        {
          "run_id": "run-doc-preview",
          "imported": 3,
          "skipped": 0,
          "failed": 0,
          "file_count": 3,
          "files": ["a.md", "b.md", "c.md"]
        }
        """.strip(),
        encoding="utf-8",
    )

    result = build_youtube_run_audit(
        receipts_path=str(receipts_dir),
        run_id="run-doc-preview",
        current_documents=[
            {"id": "doc-3", "title": "Gamma", "created_at": "2026-04-02T09:03:00+08:00", "metadata": {"run_id": "run-doc-preview", "channel_name": "Anthropic"}},
            {"id": "doc-2", "title": "Beta", "created_at": "2026-04-02T09:02:00+08:00", "metadata": {"run_id": "run-doc-preview", "channel_name": "Anthropic"}},
            {"id": "doc-1", "title": "Alpha", "created_at": "2026-04-02T09:01:00+08:00", "metadata": {"run_id": "run-doc-preview", "channel_name": "Anthropic"}},
        ],
        include_documents=True,
        document_limit=2,
    )

    assert result["document_count"] == 3
    assert result["document_preview_count"] == 2
    assert result["documents"] == [
        {"id": "doc-3", "title": "Gamma", "created_at": "2026-04-02T09:03:00+08:00", "channel_name": "Anthropic"},
        {"id": "doc-2", "title": "Beta", "created_at": "2026-04-02T09:02:00+08:00", "channel_name": "Anthropic"},
    ]


def test_list_recent_youtube_run_audits_builds_sorted_dashboard(tmp_path):
    from knowledge_base.youtube_run_audit import list_recent_youtube_run_audits

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-20260402-b.json").write_text(
        """
        {
          "run_id": "run-20260402-b",
          "imported": 2,
          "skipped": 0,
          "failed": 0,
          "file_count": 2,
          "files": ["b-1.md", "b-2.md"]
        }
        """.strip(),
        encoding="utf-8",
    )
    (receipts_dir / "run-20260402-a.json").write_text(
        """
        {
          "run_id": "run-20260402-a",
          "imported": 3,
          "skipped": 1,
          "failed": 0,
          "file_count": 4,
          "files": ["a-1.md", "a-2.md", "a-3.md", "a-4.md"]
        }
        """.strip(),
        encoding="utf-8",
    )

    result = list_recent_youtube_run_audits(
        receipts_path=str(receipts_dir),
        current_documents=[
            {"id": "doc-b-1", "title": "B1", "metadata": {"run_id": "run-20260402-b"}},
            {"id": "doc-b-2", "title": "B2", "metadata": {"run_id": "run-20260402-b"}},
            {"id": "doc-a-1", "title": "A1", "metadata": {"run_id": "run-20260402-a"}},
        ],
        limit=10,
    )

    assert result["run_count"] == 2
    assert [item["run_id"] for item in result["runs"]] == ["run-20260402-b", "run-20260402-a"]
    assert result["runs"][0]["drift_status"] == "in_sync"
    assert result["runs"][1]["drift_status"] == "drifted"
    assert result["summary"] == {"in_sync": 1, "drifted": 1, "missing_receipt": 0}


def test_list_recent_youtube_run_audits_can_filter_drift_only(tmp_path):
    from knowledge_base.youtube_run_audit import list_recent_youtube_run_audits

    receipts_dir = tmp_path / "receipts"
    receipts_dir.mkdir()
    (receipts_dir / "run-drift.json").write_text(
        """
        {
          "run_id": "run-drift",
          "imported": 2,
          "skipped": 0,
          "failed": 0,
          "file_count": 2,
          "files": ["a.md", "b.md"]
        }
        """.strip(),
        encoding="utf-8",
    )
    (receipts_dir / "run-sync.json").write_text(
        """
        {
          "run_id": "run-sync",
          "imported": 1,
          "skipped": 0,
          "failed": 0,
          "file_count": 1,
          "files": ["x.md"]
        }
        """.strip(),
        encoding="utf-8",
    )

    result = list_recent_youtube_run_audits(
        receipts_path=str(receipts_dir),
        current_documents=[
            {"id": "doc-sync", "title": "Sync", "metadata": {"run_id": "run-sync"}},
        ],
        limit=10,
        drift_only=True,
    )

    assert result["run_count"] == 1
    assert result["runs"][0]["run_id"] == "run-drift"
    assert result["runs"][0]["drift_status"] == "drifted"
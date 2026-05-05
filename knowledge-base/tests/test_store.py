"""存储模块测试"""

from importlib import import_module
import pytest
import sqlite3
from unittest.mock import patch, MagicMock


class TestInitDb:
    """测试数据库初始化"""

    def test_创建表结构(self, tmp_path):
        """初始化后应创建 documents、knowledge_inbox 和 telegram_state 表"""
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "documents" in tables
        assert "knowledge_inbox" in tables
        assert "telegram_state" in tables
        assert "knowledge_governance_receipts" in tables

        conn.close()

    def test_开启WAL模式(self, tmp_path):
        """初始化后应开启 WAL 日志模式"""
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        cursor = conn.execute("PRAGMA journal_mode")
        mode = cursor.fetchone()[0]
        assert mode == "wal"

        conn.close()

    def test_初始化后设置busy_timeout(self, tmp_path):
        """初始化后应设置统一 busy timeout，避免共享 SQLite 热点直接硬失败。"""
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        cursor = conn.execute("PRAGMA busy_timeout")
        timeout_ms = cursor.fetchone()[0]
        assert timeout_ms == 5000

        conn.close()

    def test_初始化后写入schema版本(self, tmp_path):
        """初始化后应登记 knowledge-base schema 版本。"""
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        row = conn.execute(
            "SELECT version FROM schema_versions WHERE schema_name = ?",
            ("knowledge_base.store",),
        ).fetchone()

        assert row is not None
        from knowledge_base.store import KNOWLEDGE_BASE_SCHEMA_VERSION
        assert row[0] == KNOWLEDGE_BASE_SCHEMA_VERSION
        conn.close()

    def test_拒绝更高schema版本数据库(self, tmp_path):
        """遇到未来 schema 版本时应显式失败，而不是静默继续。"""
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "future.db")
        conn = sqlite3.connect(db_path)
        conn.execute(
            """
            CREATE TABLE schema_versions (
                schema_name TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "INSERT INTO schema_versions (schema_name, version) VALUES (?, ?)",
            ("knowledge_base.store", 99),
        )
        conn.commit()
        conn.close()

        with pytest.raises(RuntimeError, match="schema version"):
            init_db(db_path)

    def test_创建知识对象表结构(self, tmp_path):
        """初始化后应创建 knowledge_objects 和 knowledge_relations 表。"""
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "knowledge_objects" in tables
        assert "knowledge_relations" in tables
        conn.close()

    def test_创建知识反馈表结构(self, tmp_path):
        """初始化后应创建 knowledge_feedback 表。"""
        from knowledge_base.store import init_db

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "knowledge_feedback" in tables
        conn.close()

    def test_store拆分后子模块可导入且facade继续暴露兼容接口(self):
        """store 拆分后，领域子模块与 facade 入口都必须继续可用。"""
        inbox_module = import_module("knowledge_base.store_inbox")
        document_module = import_module("knowledge_base.store_documents")
        ckr_module = import_module("knowledge_base.store_ckr")
        views_module = import_module("knowledge_base.store_views")
        feedback_module = import_module("knowledge_base.store_feedback")

        from knowledge_base.store import (
            _row_to_dict,
            enqueue_knowledge_inbox_item,
            record_knowledge_feedback,
            save_document,
            upsert_knowledge_object,
            upsert_registered_view,
        )

        assert callable(inbox_module.enqueue_knowledge_inbox_item)
        assert callable(document_module.save_document)
        assert callable(ckr_module.upsert_knowledge_object)
        assert callable(views_module.upsert_registered_view)
        assert callable(feedback_module.record_knowledge_feedback)
        assert callable(enqueue_knowledge_inbox_item)
        assert callable(save_document)
        assert callable(upsert_knowledge_object)
        assert callable(upsert_registered_view)
        assert callable(record_knowledge_feedback)
        assert callable(_row_to_dict)


class TestKnowledgeInboxStateMachine:
    def test_extract_done_requires_document_id_and_does_not_fake_success(self, tmp_path):
        from knowledge_base.store import enqueue_knowledge_inbox_item, get_knowledge_inbox_item, init_db, mark_knowledge_inbox_extract_done

        conn = init_db(str(tmp_path / "kb.db"))
        result = enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "telegram_longtext",
                "source_item_id": "msg-empty-doc",
                "title": "空 document id",
                "raw_content": "正文",
                "attempt_count": 2,
                "last_error": "previous failure",
            },
        )

        with pytest.raises(ValueError, match="document_id"):
            mark_knowledge_inbox_extract_done(conn, inbox_id=result["inbox_id"], document_id="")

        item = get_knowledge_inbox_item(conn, result["inbox_id"])
        assert item["extract_status"] == "pending"
        assert item["document_id"] == ""
        assert item["attempt_count"] == 2
        conn.close()

    def test_stage_success_resets_current_retry_budget(self, tmp_path):
        from knowledge_base.store import (
            enqueue_knowledge_inbox_item,
            get_knowledge_inbox_item,
            init_db,
            mark_knowledge_inbox_extract_done,
            mark_knowledge_inbox_triage_done,
        )

        conn = init_db(str(tmp_path / "kb.db"))
        result = enqueue_knowledge_inbox_item(
            conn,
            {
                "source_type": "telegram_longtext",
                "source_item_id": "msg-reset-attempts",
                "title": "重试预算重置",
                "raw_content": "正文",
                "attempt_count": 2,
                "last_error": "previous failure",
            },
        )

        mark_knowledge_inbox_extract_done(conn, inbox_id=result["inbox_id"], document_id="doc-reset")
        after_extract = get_knowledge_inbox_item(conn, result["inbox_id"])
        assert after_extract["attempt_count"] == 0
        assert after_extract["last_error"] == ""

        conn.execute(
            "UPDATE knowledge_inbox SET attempt_count = 3, last_error = 'triage failed' WHERE id = ?",
            (result["inbox_id"],),
        )
        conn.commit()
        mark_knowledge_inbox_triage_done(
            conn,
            inbox_id=result["inbox_id"],
            route_decision="knowledge",
            triage_payload={"route": "knowledge", "object_candidates": []},
        )
        after_triage = get_knowledge_inbox_item(conn, result["inbox_id"])
        assert after_triage["attempt_count"] == 0
        assert after_triage["last_error"] == ""
        assert after_triage["write_status"] == "pending"
        conn.close()


class TestSaveDocument:
    """测试文档保存"""

    def test_保存文档并查询元数据(self, tmp_path):
        """保存文档后，应能通过 ID 查询到完整元数据"""
        from knowledge_base.store import init_db, save_document, get_document

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        mock_collection = MagicMock()

        doc = {
            "title": "测试文章",
            "url": "https://example.com/test",
            "source_type": "url",
            "content_hash": "abc123",
            "tags": ["python", "测试"],
            "metadata": {
                "score": "85",
                "archive_reason": "high_score",
                "run_id": "20260324-064500-daily-briefing",
            },
        }
        chunks = ["第一段内容", "第二段内容"]
        embeddings = [[0.1, 0.2], [0.3, 0.4]]

        doc_id = save_document(conn, mock_collection, doc, chunks, embeddings)

        # 查询回来验证
        saved = get_document(conn, doc_id)
        assert saved["title"] == "测试文章"
        assert saved["url"] == "https://example.com/test"
        assert saved["source_type"] == "url"
        assert saved["chunk_count"] == 2
        assert saved["metadata"]["score"] == "85"
        assert saved["metadata"]["archive_reason"] == "high_score"

        # ChromaDB 应该被调用
        mock_collection.add.assert_called_once()

        conn.close()

    def test_向量写入失败时回滚sqlite元数据(self, tmp_path):
        """向量写入失败时，不应残留 SQLite 元数据或去重记录。"""
        from knowledge_base.store import init_db, save_document, document_exists

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)
        mock_collection = MagicMock()
        mock_collection.add.side_effect = RuntimeError("vector add failed")

        doc = {
            "title": "向量失败测试",
            "url": "https://example.com/vector-fail",
            "source_type": "url",
            "content_hash": "vector-fail-hash",
            "tags": [],
        }

        with pytest.raises(RuntimeError, match="vector add failed"):
            save_document(
                conn,
                mock_collection,
                doc,
                ["正文内容"],
                [[0.1, 0.2]],
                archive_path=str(tmp_path / "archive"),
                original_content="正文内容",
            )

        count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        assert count == 0
        assert document_exists(conn, url="https://example.com/vector-fail") is False
        assert document_exists(conn, content_hash="vector-fail-hash") is False

        conn.close()

    def test_归档失败时回滚sqlite和向量写入(self, tmp_path):
        """归档失败时，不应静默成功，且需要清理已写入的向量状态。"""
        from knowledge_base.store import init_db, save_document

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)
        mock_collection = MagicMock()

        doc = {
            "title": "归档失败测试",
            "url": "https://example.com/archive-fail",
            "source_type": "url",
            "content_hash": "archive-fail-hash",
            "tags": [],
        }

        with patch("knowledge_base.store._archive_document", side_effect=RuntimeError("archive failed")):
            with pytest.raises(RuntimeError, match="archive failed"):
                save_document(
                    conn,
                    mock_collection,
                    doc,
                    ["正文内容"],
                    [[0.1, 0.2]],
                    archive_path=str(tmp_path / "archive"),
                    original_content="正文内容",
                )

        count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        assert count == 0
        mock_collection.add.assert_called_once()
        mock_collection.delete.assert_called_once()

        conn.close()


class TestKnowledgeGovernance:
    """测试 CKR governance / feedback owner。"""

    def test_list_ckr_review_candidates优先返回compiled_claim(self, tmp_path):
        from knowledge_base.store import init_db, list_ckr_review_candidates, upsert_knowledge_object

        conn = init_db(str(tmp_path / "kb.db"))
        topic_id = upsert_knowledge_object(
            conn,
            object_type="topic",
            title="AI Agents",
            canonical_text="主题聚合",
            authority_level="compiled",
            primary_topic="ai-agents",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
        )
        claim_id = upsert_knowledge_object(
            conn,
            object_type="claim",
            title="CLI-first 更稳",
            canonical_text="CLI-first agent 在可控性上更稳。",
            authority_level="compiled",
            primary_topic="ai-agents",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
        )

        items = list_ckr_review_candidates(conn, limit=10)

        assert items[0]["id"] == claim_id
        assert items[0]["recommended_decision"] == "promote"
        assert items[1]["id"] == topic_id
        conn.close()

    def test_list_ckr_review_candidates_supports_newest_and_search(self, tmp_path):
        from knowledge_base.store import init_db, list_ckr_review_candidates, upsert_knowledge_object

        conn = init_db(str(tmp_path / "kb.db"))
        old_id = upsert_knowledge_object(
            conn,
            object_type="claim",
            title="旧对象需要审批",
            canonical_text="旧对象正文",
            authority_level="compiled",
            primary_topic="旧主题",
            source_refs=[{"document_id": "doc-old"}],
            status="review_pending",
            object_id="old-claim",
        )
        conn.execute(
            "UPDATE knowledge_objects SET updated_at = '2026-04-24T10:00:00+00:00' WHERE id = ?",
            (old_id,),
        )
        new_id = upsert_knowledge_object(
            conn,
            object_type="claim",
            title="APT在ViT-L和ViT-H上分别实现40%和50%吞吐量提升且不损失性能",
            canonical_text="APT claim body",
            authority_level="compiled",
            primary_topic="视觉Transformer",
            source_refs=[{"document_id": "doc-new"}],
            status="review_pending",
            governance_status="under_review",
            object_id="new-apt-claim",
        )

        items = list_ckr_review_candidates(conn, limit=10)
        searched = list_ckr_review_candidates(conn, limit=10, query="ViT-L")

        assert [item["id"] for item in items[:2]] == [new_id, old_id]
        assert [item["id"] for item in searched] == [new_id]
        conn.close()

    def test_list_ckr_review_candidates_omits_terminal_review_decisions(self, tmp_path):
        from knowledge_base.store import init_db, list_ckr_review_candidates, upsert_knowledge_object

        conn = init_db(str(tmp_path / "kb.db"))
        candidate_id = upsert_knowledge_object(
            conn,
            object_type="claim",
            title="仍需人工审批",
            canonical_text="这个对象还在审批队列里。",
            authority_level="compiled",
            primary_topic="governance",
            source_refs=[{"document_id": "doc-candidate"}],
            status="review_pending",
            governance_status="candidate",
            object_id="candidate-claim",
        )
        upsert_knowledge_object(
            conn,
            object_type="claim",
            title="已经继续观察",
            canonical_text="这个对象已经不需要审批按钮。",
            authority_level="compiled",
            primary_topic="governance",
            source_refs=[{"document_id": "doc-held"}],
            status="shadow",
            governance_status="held",
            object_id="held-claim",
        )
        upsert_knowledge_object(
            conn,
            object_type="claim",
            title="已经驳回",
            canonical_text="这个对象已经被驳回。",
            authority_level="compiled",
            primary_topic="governance",
            source_refs=[{"document_id": "doc-rejected"}],
            status="rejected",
            governance_status="rejected",
            object_id="rejected-claim",
        )

        items = list_ckr_review_candidates(conn, limit=10)

        assert [item["id"] for item in items] == [candidate_id]
        conn.close()

    def test_apply_ckr_review_decision会晋升formal并记录审阅人(self, tmp_path):
        from knowledge_base.store import apply_ckr_review_decision, get_knowledge_object, init_db, upsert_knowledge_object
        from services.app.knowledge_index_sync import get_dirty_objects

        conn = init_db(str(tmp_path / "kb.db"))
        object_id = upsert_knowledge_object(
            conn,
            object_type="procedure",
            title="部署步骤",
            canonical_text="先本地验证，再部署。",
            authority_level="compiled",
            primary_topic="deployment",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
        )

        updated = apply_ckr_review_decision(
            conn,
            knowledge_id=object_id,
            decision="promote",
            reviewed_by="operator",
            review_note="通过",
        )
        stored = get_knowledge_object(conn, object_id)

        assert updated["authority_level"] == "formal"
        assert updated["status"] == "promoted"
        assert updated["reviewed_by"] == "operator"
        assert stored["authority_level"] == "formal"
        assert stored["status"] == "promoted"
        dirty = get_dirty_objects(conn)
        assert dirty[0]["object_id"] == object_id
        assert dirty[0]["mutation_type"] == "review"
        conn.close()

    def test_apply_ckr_review_decision可切换为held并暴露治理状态(self, tmp_path):
        from knowledge_base.store import apply_ckr_review_decision, get_knowledge_object, init_db, upsert_knowledge_object

        conn = init_db(str(tmp_path / "kb.db"))
        object_id = upsert_knowledge_object(
            conn,
            object_type="claim",
            title="还需要继续观察",
            canonical_text="该知识对象暂不晋升。",
            authority_level="compiled",
            primary_topic="governance",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
        )

        updated = apply_ckr_review_decision(
            conn,
            knowledge_id=object_id,
            decision="hold",
            reviewed_by="operator",
            review_note="保留待后续观察",
        )
        stored = get_knowledge_object(conn, object_id)

        assert updated["governance_status"] == "held"
        assert updated["index_sync_status"] == "pending"
        assert stored["governance_status"] == "held"
        assert stored["index_sync_status"] == "pending"
        conn.close()

    def test_record_knowledge_feedback会持久化反馈条目(self, tmp_path):
        from knowledge_base.store import (
            init_db,
            list_knowledge_feedback,
            record_knowledge_feedback,
            upsert_knowledge_object,
        )

        conn = init_db(str(tmp_path / "kb.db"))
        object_id = upsert_knowledge_object(
            conn,
            object_type="event",
            title="OpenAI 发布新能力",
            canonical_text="事件摘要",
            authority_level="compiled",
            primary_topic="ai-agents",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
        )

        feedback_id = record_knowledge_feedback(
            conn,
            knowledge_id=object_id,
            feedback_type="wrong_summary",
            feedback_text="摘要遗漏了风险项",
            created_by="human",
        )
        items = list_knowledge_feedback(conn, knowledge_id=object_id)

        assert items[0]["id"] == feedback_id
        assert items[0]["feedback_type"] == "wrong_summary"
        assert items[0]["knowledge_id"] == object_id
        conn.close()

    def test_delete_knowledge_object会清理对象关系与反馈(self, tmp_path):
        from knowledge_base.store import (
            delete_knowledge_object,
            init_db,
            record_knowledge_feedback,
            upsert_knowledge_object,
        )
        from services.app.knowledge_index_sync import get_dirty_objects

        conn = init_db(str(tmp_path / "kb.db"))
        source_id = upsert_knowledge_object(
            conn,
            object_type="event",
            title="OpenAI 发布新能力",
            canonical_text="事件摘要",
            authority_level="compiled",
            primary_topic="ai-agents",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
        )
        target_id = upsert_knowledge_object(
            conn,
            object_type="claim",
            title="CLI-first 更稳",
            canonical_text="CLI-first agent 更稳。",
            authority_level="compiled",
            primary_topic="ai-agents",
            source_refs=[{"document_id": "doc-1"}],
            status="review_pending",
        )
        conn.execute(
            """
            INSERT INTO knowledge_relations (id, subject_id, relation_type, object_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("rel-1", source_id, "supports", target_id, "2026-04-12T00:00:00+00:00"),
        )
        record_knowledge_feedback(
            conn,
            knowledge_id=target_id,
            feedback_type="wrong_summary",
            feedback_text="需要清理",
            created_by="operator",
        )

        result = delete_knowledge_object(conn, knowledge_id=target_id)

        assert result["deleted"] is True
        assert conn.execute("SELECT COUNT(*) FROM knowledge_objects WHERE id = ?", (target_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM knowledge_feedback WHERE knowledge_id = ?", (target_id,)).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM knowledge_relations WHERE object_id = ? OR subject_id = ?",
            (target_id, target_id),
        ).fetchone()[0] == 0
        dirty = get_dirty_objects(conn)
        assert any(item["object_id"] == target_id and item["mutation_type"] == "delete" for item in dirty)
        conn.close()

    def test_view_registry可注册并读取(self, tmp_path):
        from knowledge_base.store import get_registered_view, init_db, list_registered_views, upsert_registered_view

        conn = init_db(str(tmp_path / "kb.db"))
        created = upsert_registered_view(
            conn,
            view_type="event_dossier",
            generation_params={"knowledge_id": "event-1"},
            depends_on=["event-1", "claim-1"],
            dependency_state={"object_count": 2},
            output_path=str(tmp_path / "views" / "event-1.md"),
            allow_auto_refresh=True,
            view_id="view-1",
        )

        fetched = get_registered_view(conn, "view-1")
        listed = list_registered_views(conn)

        assert created["view_id"] == "view-1"
        assert fetched["generation_params"]["knowledge_id"] == "event-1"
        assert fetched["depends_on"] == ["event-1", "claim-1"]
        assert fetched["dependency_state"]["object_count"] == 2
        assert fetched["allow_auto_refresh"] is True
        assert listed[0]["view_id"] == "view-1"
        conn.close()

    def test_url去重检测(self, tmp_path):
        """已存在的 URL 应被检测为重复"""
        from knowledge_base.store import init_db, save_document, document_exists

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)
        mock_collection = MagicMock()

        doc = {
            "title": "测试",
            "url": "https://example.com/dup",
            "source_type": "url",
            "content_hash": "hash1",
            "tags": [],
        }
        save_document(conn, mock_collection, doc, ["内容"], [[0.1]])

        assert document_exists(conn, url="https://example.com/dup") is True
        assert document_exists(conn, url="https://example.com/other") is False

        conn.close()

    def test_content_hash去重检测(self, tmp_path):
        """相同 content_hash 应被检测为重复"""
        from knowledge_base.store import init_db, save_document, document_exists

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)
        mock_collection = MagicMock()

        doc = {
            "title": "测试",
            "url": "",
            "source_type": "file",
            "content_hash": "same_hash",
            "tags": [],
        }
        save_document(conn, mock_collection, doc, ["内容"], [[0.1]])

        assert document_exists(conn, content_hash="same_hash") is True
        assert document_exists(conn, content_hash="diff_hash") is False

        conn.close()

    def test_列出最近文档(self, tmp_path):
        """list_documents 应按时间倒序返回最近的文档"""
        from knowledge_base.store import init_db, save_document, list_documents

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)
        mock_collection = MagicMock()

        for i in range(5):
            doc = {
                "title": f"文档{i}",
                "url": f"https://example.com/{i}",
                "source_type": "url",
                "content_hash": f"hash_{i}",
                "tags": [],
            }
            save_document(conn, mock_collection, doc, [f"内容{i}"], [[float(i)]])

        docs = list_documents(conn, limit=3)
        assert len(docs) == 3
        # 最新的应排在前面
        assert docs[0]["title"] == "文档4"

        conn.close()

    def test_document_matches_filters支持youtube事件信号过滤(self):
        """统一过滤器应支持按 YouTube 事件信号与频道元数据过滤。"""
        from knowledge_base.store import document_matches_filters

        doc = {
            "id": "doc-youtube-1",
            "title": "OpenAI 模型更新",
            "source_type": "youtube_video_brief",
            "tags": ["youtube", "ai"],
            "metadata": {
                "source_skill": "youtube-knowledge-intake",
                "channel_name": "OpenAI",
                "video_id": "event123",
                "time_sensitivity": "timely",
                "event_signal_summary": "OpenAI 公布了新模型能力更新与发布时间窗口。",
                "event_entities": ["OpenAI", "model context window"],
                "brief_generation_mode": "llm",
                "brief_fallback_reason": "",
            },
        }

        assert document_matches_filters(doc, {"channel_name": "OpenAI"}) is True
        assert document_matches_filters(doc, {"video_id": "event123"}) is True
        assert document_matches_filters(doc, {"time_sensitivity": "timely"}) is True
        assert document_matches_filters(doc, {"event_entity": "OpenAI"}) is True
        assert document_matches_filters(doc, {"has_event_signal": True}) is True
        assert document_matches_filters(doc, {"event_entity": "Google"}) is False
        assert document_matches_filters(doc, {"time_sensitivity": "evergreen"}) is False

    def test_按metadata过滤列出文档(self, tmp_path):
        """list_documents 应支持按 metadata 和标签过滤。"""
        from knowledge_base.store import init_db, list_documents, save_document

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)
        mock_collection = MagicMock()

        save_document(
            conn,
            mock_collection,
            {
                "title": "晨报归档",
                "url": "https://example.com/a",
                "source_type": "daily_briefing_archive",
                "content_hash": "hash_a",
                "tags": ["ai", "daily-briefing"],
                "metadata": {
                    "source_skill": "daily-briefing",
                    "archive_reason": "high_score",
                    "promotion_status": "archived",
                    "run_id": "run-a",
                    "score": 85,
                    "ai_category": "AI Infra",
                },
            },
            ["内容A"],
            [[0.1]],
        )
        save_document(
            conn,
            mock_collection,
            {
                "title": "普通导入",
                "url": "https://example.com/b",
                "source_type": "url",
                "content_hash": "hash_b",
                "tags": ["misc"],
                "metadata": {},
            },
            ["内容B"],
            [[0.2]],
        )

        docs = list_documents(
            conn,
            limit=10,
            filters={
                "source_skill": "daily-briefing",
                "archive_reason": "high_score",
                "min_score": 80,
                "tag": "ai",
            },
        )

        assert len(docs) == 1
        assert docs[0]["title"] == "晨报归档"
        conn.close()

    def test_兼容历史数据库补齐metadata列(self, tmp_path):
        """旧版 documents 表初始化后应自动补齐 metadata_json 列。"""
        from knowledge_base.store import init_db

        db_path = tmp_path / "legacy.db"
        conn = sqlite3.connect(db_path)
        conn.execute(
            """
            CREATE TABLE documents (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                url TEXT DEFAULT '',
                source_type TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                file_path TEXT DEFAULT '',
                tags TEXT DEFAULT '[]',
                chunk_count INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.close()

        migrated = init_db(str(db_path))
        columns = {
            row[1]
            for row in migrated.execute("PRAGMA table_info(documents)").fetchall()
        }
        assert "metadata_json" in columns
        migrated.close()


class TestKnowledgeObjects:
    """测试 CKR v1 的知识对象落库能力。"""

    def test_upsert_knowledge_object_persists_wave1_fields(self, tmp_path):
        from knowledge_base.store import get_knowledge_object, init_db, upsert_knowledge_object

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        object_id = upsert_knowledge_object(
            conn,
            object_type="event",
            title="OpenAI 发布新能力",
            canonical_text="事件摘要",
            authority_level="compiled",
            confidence="mid",
            primary_topic="ai-agents",
            facets={"topics": ["ai-agents"]},
            source_refs=[{"document_id": "doc-1"}],
            status="shadow",
        )

        row = get_knowledge_object(conn, object_id)
        assert row is not None
        assert row["object_type"] == "event"
        assert row["authority_level"] == "compiled"
        assert row["status"] == "shadow"
        assert row["primary_topic"] == "ai-agents"
        assert row["facets"]["topics"] == ["ai-agents"]
        assert row["source_refs"] == [{"document_id": "doc-1"}]
        conn.close()

    def test_knowledge_object_primary_topic_hides_decision_log(self, tmp_path):
        from knowledge_base.store import (
            get_knowledge_object,
            init_db,
            list_knowledge_object_lightweight,
            upsert_knowledge_object,
        )

        db_path = str(tmp_path / "test.db")
        conn = init_db(db_path)

        object_id = upsert_knowledge_object(
            conn,
            object_type="topic",
            title="生成式搜索对信息检索生态的影响",
            canonical_text="主题聚合：生成式搜索对信息检索生态的影响",
            authority_level="compiled",
            confidence="high",
            primary_topic=(
                "该研究通过11,500条查询基准数据集揭示了生成式AI在搜索中的结构性影响，"
                "符合稳定知识信号标准。因此置信度为high。"
            ),
            facets={"topics": ["生成式搜索对信息检索生态的影响"]},
            source_refs=[{"document_id": "doc-search"}],
            status="promoted",
        )

        row = get_knowledge_object(conn, object_id)
        items = list_knowledge_object_lightweight(conn, limit=10)

        assert row is not None
        assert row["primary_topic"] == "生成式搜索对信息检索生态的影响"
        assert items[0]["primary_topic"] == "生成式搜索对信息检索生态的影响"
        assert "置信度" not in items[0]["primary_topic"]
        conn.close()

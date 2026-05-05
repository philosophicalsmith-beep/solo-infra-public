"""Renderer tests for event-aware output skeleton."""

from services.telegram.renderer import render_briefing


def test_render_briefing_remains_compatible_with_plain_article_payload():
    messages = render_briefing(
        [
            {
                "id": "a1",
                "title": "普通文章",
                "source": "来源A",
                "url": "https://example.com/a1",
                "score": 88,
                "summary": "普通摘要",
                "ai_category": "科技",
                "is_urgent": False,
            }
        ]
    )

    text = messages[0]
    assert "普通文章" in text
    assert "普通摘要" in text
    assert "<b>[事件]</b>" not in text
    assert "其他高能资讯" in text


def test_render_briefing_shows_event_fields_when_present():
    messages = render_briefing(
        [
            {
                "id": "a1",
                "title": "苹果发布新机",
                "source": "来源A",
                "url": "https://example.com/a1",
                "score": 92,
                "summary": "苹果发布新机并公布 AI 升级。",
                "ai_category": "科技",
                "is_urgent": False,
                "event_id": "event-001",
                "event_title": "苹果新品发布会",
                "event_lifecycle_label": "事件更新",
                "event_role": "representative",
                "folded_count": 2,
                "incremental_note": "另一篇报道补充了 AI 功能细节。",
                "related_sources": ["来源B", "来源C"],
            }
        ]
    )

    text = messages[0]
    assert "[事件] 苹果新品发布会" in text
    assert "另有 2 篇重复报道被折叠" in text
    assert "补充：另一篇报道补充了 AI 功能细节。" in text


def test_render_briefing_handles_none_and_escapes_html():
    messages = render_briefing(
        [
            {
                "id": "a1",
                "title": "标题 <危险>",
                "source": "来源 & 频道",
                "url": "https://example.com?a=1&b=2",
                "score": 88,
                "summary": None,
                "incremental_note": None,
                "event_id": "event-001",
                "event_title": "事件 <A&B>",
            }
        ]
    )

    text = messages[0]
    assert "事件 &lt;A&amp;B&gt;" in text
    assert "标题 &lt;危险&gt;" in text
    assert "来源 &amp; 频道" in text
    assert "补充：" not in text
    assert "None" not in text


def test_render_briefing_sorts_urgent_events_before_higher_score_non_urgent():
    messages = render_briefing(
        [
            {
                "id": "a1",
                "title": "普通高分",
                "source": "来源A",
                "score": 95,
                "summary": "普通高分摘要",
                "event_id": "event-normal",
                "event_title": "普通事件",
                "is_urgent": False,
            },
            {
                "id": "a2",
                "title": "紧急较低分",
                "source": "来源B",
                "score": 70,
                "summary": "紧急摘要",
                "event_id": "event-urgent",
                "event_title": "紧急事件",
                "is_urgent": True,
            },
        ]
    )

    text = messages[0]
    assert text.index("[事件] 紧急事件") < text.index("[事件] 普通事件")


def test_render_briefing_repeats_header_for_each_chunk():
    long_summary = "长摘要" * 900
    messages = render_briefing(
        [
            {
                "id": "a1",
                "title": "事件一",
                "source": "来源A",
                "score": 91,
                "summary": long_summary,
                "event_id": "event-001",
                "event_title": "事件一",
            },
            {
                "id": "a2",
                "title": "事件二",
                "source": "来源B",
                "score": 90,
                "summary": long_summary,
                "event_id": "event-002",
                "event_title": "事件二",
            },
        ]
    )

    assert len(messages) >= 2
    assert all(message.startswith("🗞️ <b>过去24小时全景概览</b>") for message in messages)
    assert all(len(message) <= 3500 for message in messages)


def test_render_briefing_handles_oversized_single_event():
    """单事件下挂大量文章导致 block 超 3500 字符时，应自动切割而非产出超长消息。"""
    articles = [
        {
            "id": f"a{i}",
            "title": f"文章标题{i}号非常长的标题用来撑大小",
            "source": f"来源{i}",
            "url": f"https://example.com/a{i}",
            "score": 80,
            "summary": "一段摘要文本" * 30,
            "event_id": "event-big",
            "event_title": "超大事件",
        }
        for i in range(30)
    ]

    messages = render_briefing(articles)

    assert all(len(message) <= 3500 for message in messages)
    assert len(messages) >= 2


def test_render_briefing_sorts_articles_representative_first():
    """事件内 representative 文章排在 incremental 前面。"""
    messages = render_briefing(
        [
            {
                "id": "a2",
                "title": "增量报道",
                "source": "B",
                "score": 90,
                "summary": "增量",
                "event_id": "e1",
                "event_title": "事件",
                "event_role": "incremental",
            },
            {
                "id": "a1",
                "title": "代表报道",
                "source": "A",
                "score": 80,
                "summary": "代表",
                "event_id": "e1",
                "event_title": "事件",
                "event_role": "representative",
            },
        ]
    )

    text = messages[0]
    assert text.index("代表报道") < text.index("增量报道")


def test_render_briefing_uses_score_badge_instead_of_raw_number():
    """分数显示为等级标识而非裸数字。"""
    messages = render_briefing(
        [
            {
                "id": "a1",
                "title": "高分文章",
                "source": "A",
                "score": 90,
                "summary": "摘要",
                "event_id": "e1",
                "event_title": "事件",
            }
        ]
    )

    text = messages[0]
    assert "90分" not in text
    assert "高度相关" in text


def test_render_briefing_event_sort_is_stable():
    """同分事件排序稳定。"""
    articles = [
        {
            "id": "a1",
            "title": "A事件文章",
            "source": "X",
            "score": 80,
            "summary": "s",
            "event_id": "event-a",
            "event_title": "A事件",
        },
        {
            "id": "a2",
            "title": "B事件文章",
            "source": "Y",
            "score": 80,
            "summary": "s",
            "event_id": "event-b",
            "event_title": "B事件",
        },
    ]

    first_messages = render_briefing(articles)
    second_messages = render_briefing(articles)

    assert first_messages == second_messages

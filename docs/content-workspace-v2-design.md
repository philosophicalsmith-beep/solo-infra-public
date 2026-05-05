# Content Workspace V2 Design Spec

## 1. Positioning

Content Workspace V1 answers:

```text
How should this one headline article be written?
```

Content Workspace V2 answers:

```text
What should be written over the long term, which ideas are gaining momentum, how should series continue, and what did publishing teach us?
```

V2 is not a CMS. It is a content asset system for `示例账号`: topic assets, OpenChronicle cases, series planning, revision memory, and feedback receipts. Hermes remains the only agent cockpit. Content Workspace stays a service/control-plane capability consumed by Hermes and skills.

## 2. Non-Goals

V2 does not prioritize:

- multi-account platform management
- multi-channel distribution
- WeChat layout editing
- automatic publishing
- complex Web UI
- a large content calendar

These are downstream surfaces. V2 first makes the content thinking durable.

## 3. Core Objects

### 3.1 Topic Asset

A topic asset is a durable writing opportunity, not one generated candidate.

Fields:

```text
topic_id
account_id
status                 # observing / writable / written / parked / abandoned
title
core_question
target_reader
reader_pain
current_core_judgement
judgement_history_json
writing_angles_json
linked_hotlist_refs_json
linked_world_intel_refs_json
linked_knowledge_refs_json
linked_openchronicle_case_ids_json
duplicate_risk_json
alternative_angles_json
created_at
updated_at
```

Rules:

- `current_core_judgement` can evolve, but old judgements are append-only history.
- `writable` requires enough evidence, at least one counterpoint, and either an OpenChronicle case or an explicit `observation_only` limitation.
- `written` means at least one final or draft article exists.
- `parked` means worth tracking but not ready.
- `abandoned` means not worth writing unless new evidence appears.

### 3.2 OpenChronicle Case

OpenChronicle cases are first-class content evidence. The main path is Hermes / skill querying the local OpenChronicle MCP and normalizing real work cases before handing them to Content Workspace; the service layer should not call MCP directly.

Stable case contract:

```text
openchronicle_recent_work_cases
input: limit, focus_hint, since_days
output:
  entry_id
  title
  summary
  project
  timestamp
  ref_url
  case_type
  writing_value
```

Allowed `case_type`:

```text
decision_scene
pitfall
project_turning_point
feedback_summary
counterexample
```

Rules:

- If there is no external URL, `ref_url` is `openchronicle://entry/<entry_id>`.
- Every case must say what claim it can support through `writing_value`.
- The system must not invent first-person experience. If a case is missing, the draft context must say the article can only be written as observation/judgement.
- SQLite tables for this shape are optional cache/fallback surfaces, not the source of truth.

### 3.3 Series

A series records continuity across articles.

Fields:

```text
series_id
account_id
name
thesis
target_reader
status                 # active / paused / completed
article_ids_json
last_position
next_recommended_question
avoid_repeating_json
created_at
updated_at
```

Rules:

- A topic may belong to zero or one primary series in V2.
- Series planning must include what the previous article already covered.
- The next article recommendation must include what should not be repeated.

### 3.4 Revision Memory

V2 records how a draft changed, not just the latest text.

Fields:

```text
revision_id
project_id
version
draft_title
draft_body
self_review_json
human_feedback_json
revision_notes
deleted_but_valuable_json
created_by
created_at
```

Rules:

- Human edits are stored as feedback or later versions, not silent overwrites.
- Deleted but valuable paragraphs are preserved so they can become future topic assets or supporting material.
- Revision reasons should be short and concrete: unclear reader, weak evidence, fake first-person risk, repeated angle, too much tool news, missing counterpoint.

### 3.5 Publishing Feedback Receipt

Publishing feedback starts manual or semi-automatic.

Fields:

```text
feedback_id
project_id
topic_id
series_id
is_published
published_title
published_at
read_count
like_count
favorite_count
comment_summary
reader_feedback_json
next_should_add
created_at
```

Rules:

- Feedback is append-only.
- Missing metrics are allowed.
- Feedback changes future topic scoring and series recommendations, but never rewrites old drafts.

## 4. Workflows

### 4.1 Promote Candidate To Topic Asset

```text
content_headline_candidates
-> user selects or parks candidate
-> content_topic_asset_upsert_preview
-> content_topic_asset_upsert_execute
-> receipt
```

V2 should not automatically turn every candidate into an asset. Only user-confirmed or repeatedly resurfacing topics are promoted.

### 4.2 Case Library Intake

```text
Hermes queries OpenChronicle MCP
-> normalize to openchronicle_recent_work_cases case contract
-> content_case_asset_candidates
-> user/agent confirms case_type and writing_value
-> case saved or linked to topic
```

The read model stays separate from the asset library. The read model is a source; the case library is curated content material.

### 4.3 Series Planning

```text
topic asset
-> find related written articles
-> detect repeated judgement / angle
-> recommend next question
-> create or update series
```

The recommendation must explain:

- why this topic belongs in the series
- what the previous article already said
- what this article should add
- which wording or judgement should not repeat

### 4.4 Revision Loop

```text
draft v1
-> self review
-> human feedback
-> draft v2 / v3
-> final version
-> preserve useful deleted paragraphs
```

This remains a local content workspace operation. It does not publish externally.

### 4.5 Feedback Loop

```text
manual publish receipt
-> update topic asset score
-> update series next recommendation
-> create follow-up topic if reader feedback reveals a new pain
```

Feedback should affect future prioritization, not retroactively change the article.

## 5. Suggested V2 Tool Contracts

L0 read tools:

- `content_topic_assets`: list topic assets by status, focus, series, duplicate risk.
- `content_topic_asset_detail`: return one asset with evidence, cases, history, and next actions.
- `content_openchronicle_cases`: read curated or recent case library entries.
- `content_series_plan`: show active series, last position, next recommended question.
- `content_revision_history`: show draft versions, feedback, and preserved deleted material.

L1 append-only write tools:

- `content_topic_asset_record`
- `content_openchronicle_case_record`
- `content_series_record`
- `content_revision_record`
- `content_publish_feedback_record`

Every L1 tool needs:

- `request_id`
- actor
- reason
- idempotency fingerprint
- receipt

## 6. Scoring

Topic score should combine:

- clear `core_question`
- clear `target_reader`
- concrete `reader_pain`
- strength of `current_core_judgement`
- at least two evidence refs
- at least one counterpoint
- OpenChronicle case freshness and writing value
- duplicate risk
- series fit
- post-publish feedback from related articles

High duplicate risk should not always discard a topic. It should block immediate draft context and return alternative angles.

## 7. Minimal Implementation Order

1. Formalize Hermes / skill use of OpenChronicle MCP and make V1 emit clear `openchronicle_mcp_guidance`.
2. Add topic asset tables and read-only listing/detail.
3. Add duplicate index over written `title`, `core_judgement`, and `writing_angle`.
4. Add curated OpenChronicle case records with `case_type` and `writing_value`.
5. Add series records and next-article recommendation.
6. Add revision memory.
7. Add manual publish feedback receipt.

Each step should ship with narrow service tests and control-plane tests. New SQLite schema must be registered in `services/src/services/sqlite_schema_guard.py`.

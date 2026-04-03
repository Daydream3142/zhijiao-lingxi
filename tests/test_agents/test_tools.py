"""Tests for Agent tool modules.

All external dependencies (MySQL, MongoDB, Neo4j, Redis, RAG retriever)
are fully mocked so tests run fast without any real services.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_async_session_ctx(session: AsyncMock) -> AsyncMock:
    """Build an async context manager that yields *session*."""
    ctx = AsyncMock()
    ctx.__aenter__ = AsyncMock(return_value=session)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


# ===========================================================================
# 1. analytics_tools
# ===========================================================================

_AT = "src.agents.tools.analytics_tools"


# ── aggregate_scores ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_aggregate_scores_normal() -> None:
    """Normal case: enrolled students with test + assignment scores."""
    from src.agents.tools.analytics_tools import aggregate_scores

    # Mock enrolled students
    enrolled_result = MagicMock()
    enrolled_result.fetchall.return_value = [("S001",), ("S002",)]

    # Mock test scores (one row per student)
    test_row_1 = MagicMock(student_id="S001", avg_score=80.0, test_count=2)
    test_row_2 = MagicMock(student_id="S002", avg_score=60.0, test_count=1)
    test_result = MagicMock()
    test_result.fetchall.return_value = [test_row_1, test_row_2]

    # Mock assignment scores
    assign_row = MagicMock(student_id="S001", avg_score=90.0, assignment_count=3)
    assign_result = MagicMock()
    assign_result.fetchall.return_value = [assign_row]

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(
        side_effect=[enrolled_result, test_result, assign_result]
    )
    ctx = _make_async_session_ctx(mock_session)

    with patch(f"{_AT}.async_session_factory", return_value=ctx):
        result = await aggregate_scores("C001")

    assert result["student_count"] == 2
    assert len(result["student_scores"]) == 2
    # S001: test_avg=80, assign_avg=90, combined=85
    s1 = next(s for s in result["student_scores"] if s["student_id"] == "S001")
    assert s1["combined_avg"] == 85.0
    assert result["overall_max"] > 0


@pytest.mark.asyncio
async def test_aggregate_scores_empty_enrollment() -> None:
    """No enrolled students returns zeros."""
    from src.agents.tools.analytics_tools import aggregate_scores

    enrolled_result = MagicMock()
    enrolled_result.fetchall.return_value = []

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=enrolled_result)
    ctx = _make_async_session_ctx(mock_session)

    with patch(f"{_AT}.async_session_factory", return_value=ctx):
        result = await aggregate_scores("C999")

    assert result["student_count"] == 0
    assert result["overall_avg"] == 0
    assert result["student_scores"] == []


# ── analyze_behavior ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_analyze_behavior_normal() -> None:
    """Normal case with behaviour logs."""
    from src.agents.tools.analytics_tools import analyze_behavior

    mock_logs = [
        {"student_id": "S001", "duration_minutes": 30},
        {"student_id": "S001", "duration_minutes": 20},
        {"student_id": "S002", "duration_minutes": 45},
    ]

    with patch(f"{_AT}.MongoRepository") as MockRepo:
        instance = MockRepo.return_value
        instance.find_many = AsyncMock(return_value=mock_logs)
        result = await analyze_behavior("C001")

    assert result["active_student_count"] == 2
    assert result["total_study_minutes"] == 95.0
    # avg = 95/2 = 47.5, engagement = min(47.5/60*100, 100)
    assert result["avg_study_minutes_per_student"] == 47.5
    assert 0 < result["engagement_score"] <= 100


@pytest.mark.asyncio
async def test_analyze_behavior_empty_logs() -> None:
    """Empty logs returns zeros."""
    from src.agents.tools.analytics_tools import analyze_behavior

    with patch(f"{_AT}.MongoRepository") as MockRepo:
        instance = MockRepo.return_value
        instance.find_many = AsyncMock(return_value=[])
        result = await analyze_behavior("C001")

    assert result["total_study_minutes"] == 0
    assert result["active_student_count"] == 0
    assert result["engagement_score"] == 0


# ── compare_progress ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_compare_progress_normal() -> None:
    """Normal case with topics and some completed."""
    from src.agents.tools.analytics_tools import compare_progress

    neo4j_records = [{"total_topics": 10, "topic_ids": [f"T{i}" for i in range(10)]}]

    scalar_result = MagicMock()
    scalar_result.scalar.return_value = 5

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=scalar_result)
    ctx = _make_async_session_ctx(mock_session)

    with (
        patch(f"{_AT}.execute_query", new_callable=AsyncMock, return_value=neo4j_records),
        patch(f"{_AT}.async_session_factory", return_value=ctx),
    ):
        result = await compare_progress("C001")

    assert result["planned_chapters"] == 10
    assert result["completed_chapters"] == 5
    assert result["actual_progress_rate"] == 0.5
    # 0.5 < 1.0 * 0.8 => is_behind True
    assert result["is_behind"] is True


@pytest.mark.asyncio
async def test_compare_progress_zero_topics() -> None:
    """Zero topics in Neo4j."""
    from src.agents.tools.analytics_tools import compare_progress

    neo4j_records: list[dict[str, Any]] = []

    scalar_result = MagicMock()
    scalar_result.scalar.return_value = 0

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=scalar_result)
    ctx = _make_async_session_ctx(mock_session)

    with (
        patch(f"{_AT}.execute_query", new_callable=AsyncMock, return_value=neo4j_records),
        patch(f"{_AT}.async_session_factory", return_value=ctx),
    ):
        result = await compare_progress("C001")

    assert result["planned_chapters"] == 0
    assert result["actual_progress_rate"] == 0
    # actual_rate(0) < planned_rate(1.0) * 0.8 => 0 < 0.8 => True
    assert result["is_behind"] is True


# ── identify_weak_points ──────────────────────────────────────


@pytest.mark.asyncio
async def test_identify_weak_points_normal() -> None:
    """Normal: some topics with records, some without."""
    from src.agents.tools.analytics_tools import identify_weak_points

    neo4j_records = [
        {"topic_id": "T1", "title": "Ethics", "difficulty": "easy", "prerequisite_titles": []},
        {"topic_id": "T2", "title": "Communication", "difficulty": "medium", "prerequisite_titles": ["Ethics"]},
    ]

    # T1 has records (attempt_count > 0 -> score_rate 0.7), T2 has none (score_rate 0.0 -> weak)
    kp_row = MagicMock(knowledge_point_id="T1", attempt_count=3)
    kp_result = MagicMock()
    kp_result.fetchall.return_value = [kp_row]

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=kp_result)
    ctx = _make_async_session_ctx(mock_session)

    with (
        patch(f"{_AT}.execute_query", new_callable=AsyncMock, return_value=neo4j_records),
        patch(f"{_AT}.async_session_factory", return_value=ctx),
    ):
        result = await identify_weak_points("C001")

    assert len(result) == 2
    # Weak items come first (sorted by is_weak desc, score_rate asc)
    assert result[0]["is_weak"] is True
    assert result[0]["topic_id"] == "T2"
    assert result[1]["is_weak"] is False


@pytest.mark.asyncio
async def test_identify_weak_points_empty_records() -> None:
    """No Neo4j topics returns empty list."""
    from src.agents.tools.analytics_tools import identify_weak_points

    with patch(f"{_AT}.execute_query", new_callable=AsyncMock, return_value=[]):
        result = await identify_weak_points("C001")

    assert result == []


# ===========================================================================
# 2. db_tools
# ===========================================================================

_DB = "src.agents.tools.db_tools"


# ── get_course_syllabus ───────────────────────────────────────


@pytest.mark.asyncio
async def test_get_course_syllabus_cache_hit() -> None:
    """Redis cache hit: should not call MySQL."""
    from src.agents.tools.db_tools import get_course_syllabus

    cached_data = {"course_id": "C001", "course_name": "Engineering Ethics"}

    with (
        patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=cached_data),
        patch(f"{_DB}.async_session_factory") as mock_factory,
    ):
        result = await get_course_syllabus("C001")

    assert result == cached_data
    mock_factory.assert_not_called()


@pytest.mark.asyncio
async def test_get_course_syllabus_cache_miss_mysql_found() -> None:
    """Redis miss, MySQL returns data, data is cached."""
    from src.agents.tools.db_tools import get_course_syllabus

    mock_course = MagicMock(
        course_id="C001",
        course_name="Engineering Ethics",
        subject_id="SUB01",
        semester="2024-Spring",
        course_info="Some info",
    )
    mock_subject = MagicMock(
        subject_name="Engineering Professionalism",
        credit=3,
        period=48,
    )

    row_result = MagicMock()
    row_result.first.return_value = (mock_course, mock_subject)

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=row_result)
    ctx = _make_async_session_ctx(mock_session)

    with (
        patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=None),
        patch(f"{_DB}.redis_set_json", new_callable=AsyncMock) as mock_set,
        patch(f"{_DB}.async_session_factory", return_value=ctx),
    ):
        result = await get_course_syllabus("C001")

    assert result is not None
    assert result["course_name"] == "Engineering Ethics"
    assert result["subject_name"] == "Engineering Professionalism"
    mock_set.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_course_syllabus_cache_miss_no_result() -> None:
    """Redis miss, MySQL returns None."""
    from src.agents.tools.db_tools import get_course_syllabus

    row_result = MagicMock()
    row_result.first.return_value = None

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=row_result)
    ctx = _make_async_session_ctx(mock_session)

    with (
        patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=None),
        patch(f"{_DB}.async_session_factory", return_value=ctx),
    ):
        result = await get_course_syllabus("C999")

    assert result is None


# ── get_teacher_profile_db ────────────────────────────────────


@pytest.mark.asyncio
async def test_get_teacher_profile_db_cache_hit() -> None:
    """Redis cache hit."""
    from src.agents.tools.db_tools import get_teacher_profile_db

    cached = {"teacher_id": "T001", "teacher_name": "Dr. Smith"}

    with (
        patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=cached),
        patch(f"{_DB}.async_session_factory") as mock_factory,
    ):
        result = await get_teacher_profile_db("T001")

    assert result == cached
    mock_factory.assert_not_called()


@pytest.mark.asyncio
async def test_get_teacher_profile_db_cache_miss_found() -> None:
    """Redis miss, MySQL returns teacher."""
    from src.agents.tools.db_tools import get_teacher_profile_db

    mock_teacher = MagicMock(
        teacher_id="T001",
        teacher_name="Dr. Smith",
        description="Expert in ethics",
        teaching_style="interactive",
        experience_years=10,
        expertise_areas='["ethics", "leadership"]',
    )

    scalar_result = MagicMock()
    scalar_result.scalar_one_or_none.return_value = mock_teacher

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=scalar_result)
    ctx = _make_async_session_ctx(mock_session)

    with (
        patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=None),
        patch(f"{_DB}.redis_set_json", new_callable=AsyncMock) as mock_set,
        patch(f"{_DB}.async_session_factory", return_value=ctx),
    ):
        result = await get_teacher_profile_db("T001")

    assert result is not None
    assert result["teacher_name"] == "Dr. Smith"
    assert result["expertise_areas"] == ["ethics", "leadership"]
    mock_set.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_teacher_profile_db_cache_miss_not_found() -> None:
    """Redis miss, MySQL returns None."""
    from src.agents.tools.db_tools import get_teacher_profile_db

    scalar_result = MagicMock()
    scalar_result.scalar_one_or_none.return_value = None

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=scalar_result)
    ctx = _make_async_session_ctx(mock_session)

    with (
        patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=None),
        patch(f"{_DB}.async_session_factory", return_value=ctx),
    ):
        result = await get_teacher_profile_db("T999")

    assert result is None


# ── save_plan_draft ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_save_plan_draft() -> None:
    """Save draft returns plan_id."""
    from src.agents.tools.db_tools import save_plan_draft

    with patch(f"{_DB}.redis_set_json", new_callable=AsyncMock) as mock_set:
        result = await save_plan_draft("PLAN001", {"title": "Lesson 1"})

    assert result == "PLAN001"
    mock_set.assert_awaited_once()
    call_args = mock_set.call_args
    assert call_args[0][0] == "draft:PLAN001"


# ── load_plan_draft ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_load_plan_draft_found() -> None:
    """Draft found in Redis."""
    from src.agents.tools.db_tools import load_plan_draft

    draft_data = {"title": "Lesson 1"}
    with patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=draft_data):
        result = await load_plan_draft("PLAN001")

    assert result == draft_data


@pytest.mark.asyncio
async def test_load_plan_draft_not_found() -> None:
    """Draft not found in Redis returns None."""
    from src.agents.tools.db_tools import load_plan_draft

    with patch(f"{_DB}.redis_get_json", new_callable=AsyncMock, return_value=None):
        result = await load_plan_draft("PLAN999")

    assert result is None


# ── delete_plan_draft ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_delete_plan_draft() -> None:
    """Delete calls redis_delete with correct key."""
    from src.agents.tools.db_tools import delete_plan_draft

    with patch(f"{_DB}.redis_delete", new_callable=AsyncMock) as mock_del:
        await delete_plan_draft("PLAN001")

    mock_del.assert_awaited_once_with("draft:PLAN001")


# ── commit_plan ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_commit_plan_insert_new() -> None:
    """Insert new plan when none exists."""
    from src.agents.tools.db_tools import commit_plan

    # scalar_one_or_none returns None -> new insert
    select_result = MagicMock()
    select_result.scalar_one_or_none.return_value = None

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=select_result)
    mock_session.add = MagicMock()

    # session.begin() context manager
    begin_ctx = AsyncMock()
    begin_ctx.__aenter__ = AsyncMock(return_value=None)
    begin_ctx.__aexit__ = AsyncMock(return_value=False)
    mock_session.begin = MagicMock(return_value=begin_ctx)

    ctx = _make_async_session_ctx(mock_session)

    with patch(f"{_DB}.async_session_factory", return_value=ctx):
        result = await commit_plan("PLAN001", "C001", "T001", '{"title":"Lesson"}')

    assert result == "PLAN001"
    mock_session.add.assert_called_once()


@pytest.mark.asyncio
async def test_commit_plan_update_existing() -> None:
    """Update existing plan."""
    from src.agents.tools.db_tools import commit_plan

    existing_plan = MagicMock()
    existing_plan.content = '{"old": true}'
    existing_plan.version = 1

    select_result = MagicMock()
    select_result.scalar_one_or_none.return_value = existing_plan

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=select_result)

    begin_ctx = AsyncMock()
    begin_ctx.__aenter__ = AsyncMock(return_value=None)
    begin_ctx.__aexit__ = AsyncMock(return_value=False)
    mock_session.begin = MagicMock(return_value=begin_ctx)

    ctx = _make_async_session_ctx(mock_session)

    with patch(f"{_DB}.async_session_factory", return_value=ctx):
        result = await commit_plan(
            "PLAN001", "C001", "T001", '{"new": true}', version=2
        )

    assert result == "PLAN001"
    assert existing_plan.content == '{"new": true}'
    assert existing_plan.version == 2


# ===========================================================================
# 3. neo4j_tools
# ===========================================================================

_N4J = "src.agents.tools.neo4j_tools"


# ── get_knowledge_details ─────────────────────────────────────


@pytest.mark.asyncio
async def test_get_knowledge_details_normal() -> None:
    """Returns knowledge point details from Neo4j."""
    from src.agents.tools.neo4j_tools import get_knowledge_details

    neo4j_records = [
        {
            "topic_id": "TP001",
            "title": "Professional Ethics",
            "level": "foundational",
            "difficulty": "easy",
            "keywords": ["ethics", "integrity"],
            "core_competency": "ethical reasoning",
            "prerequisite_titles": ["Introduction to Engineering"],
        },
        {
            "topic_id": "TP002",
            "title": "Teamwork",
            "level": "intermediate",
            "difficulty": "medium",
            "keywords": ["team", "collaboration"],
            "core_competency": "collaboration",
            "prerequisite_titles": [],
        },
    ]

    with patch(f"{_N4J}.execute_query", new_callable=AsyncMock, return_value=neo4j_records):
        result = await get_knowledge_details(["TP001", "TP002"])

    assert len(result) == 2
    assert result[0]["topic_id"] == "TP001"
    assert result[0]["prerequisite_titles"] == ["Introduction to Engineering"]
    assert result[1]["keywords"] == ["team", "collaboration"]


@pytest.mark.asyncio
async def test_get_knowledge_details_empty_input() -> None:
    """Empty input returns empty list without calling Neo4j."""
    from src.agents.tools.neo4j_tools import get_knowledge_details

    with patch(f"{_N4J}.execute_query", new_callable=AsyncMock) as mock_eq:
        result = await get_knowledge_details([])

    assert result == []
    mock_eq.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_knowledge_details_missing_fields() -> None:
    """Records with missing optional fields get defaults."""
    from src.agents.tools.neo4j_tools import get_knowledge_details

    neo4j_records = [
        {"topic_id": "TP003"},  # all optional fields missing
    ]

    with patch(f"{_N4J}.execute_query", new_callable=AsyncMock, return_value=neo4j_records):
        result = await get_knowledge_details(["TP003"])

    assert len(result) == 1
    assert result[0]["title"] == ""
    assert result[0]["keywords"] == []
    assert result[0]["prerequisite_titles"] == []


# ── get_prerequisite_resources ────────────────────────────────


@pytest.mark.asyncio
async def test_get_prerequisite_resources_normal() -> None:
    """Normal: returns resources with score normalization."""
    from src.agents.tools.neo4j_tools import get_prerequisite_resources

    neo4j_records = [
        {
            "resource_id": "R001",
            "prereq_topic_id": "TP_PRE1",
            "prereq_title": "Intro Ethics",
            "resource_type": "document",
            "format": "pdf",
            "relevance_score": 85,
        },
        {
            "resource_id": "R002",
            "prereq_topic_id": "TP_PRE2",
            "prereq_title": "Basics",
            "resource_type": "video",
            "format": "mp4",
            "relevance_score": 150,  # will be clamped to 1.0
        },
    ]

    with patch(f"{_N4J}.execute_query", new_callable=AsyncMock, return_value=neo4j_records):
        result = await get_prerequisite_resources(["TP001"], limit=5)

    assert len(result) == 2
    # 85/100 = 0.85
    assert result[0]["score"] == 0.85
    assert result[0]["source"] == "prerequisite"
    assert result[0]["metadata"]["resource_type"] == "document"
    # 150/100 clamped to 1.0
    assert result[1]["score"] == 1.0


@pytest.mark.asyncio
async def test_get_prerequisite_resources_empty_input() -> None:
    """Empty input returns empty list."""
    from src.agents.tools.neo4j_tools import get_prerequisite_resources

    with patch(f"{_N4J}.execute_query", new_callable=AsyncMock) as mock_eq:
        result = await get_prerequisite_resources([])

    assert result == []
    mock_eq.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_prerequisite_resources_score_normalization() -> None:
    """Score None defaults to 0, raw_score / 100 and clamped."""
    from src.agents.tools.neo4j_tools import get_prerequisite_resources

    neo4j_records = [
        {
            "resource_id": "R003",
            "prereq_topic_id": "TP_PRE3",
            "prereq_title": "Prereq",
            "resource_type": "article",
            "format": "html",
            "relevance_score": None,  # should become 0
        },
    ]

    with patch(f"{_N4J}.execute_query", new_callable=AsyncMock, return_value=neo4j_records):
        result = await get_prerequisite_resources(["TP005"])

    assert result[0]["score"] == 0.0


# ===========================================================================
# 4. rag_tools
# ===========================================================================

_RAG = "src.agents.tools.rag_tools"
_RETRIEVER = "src.agents.tools.rag_tools._semantic_search"
_GRAPH_REC = "src.agents.tools.rag_tools._graph_recommend"


# ── semantic_search ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_semantic_search_basic() -> None:
    """Basic search without filters."""
    from src.agents.tools.rag_tools import semantic_search

    mock_results = [
        {"resource_id": "R1", "text": "Ethics overview", "score": 0.95, "metadata": {}},
    ]

    with patch(_RETRIEVER, return_value=mock_results) as mock_ss:
        result = await semantic_search("ethics in engineering", top_k=10)

    assert result == mock_results
    mock_ss.assert_called_once_with("ethics in engineering", top_k=10, filters=None)


@pytest.mark.asyncio
async def test_semantic_search_with_both_filters() -> None:
    """Search with course_id AND chapter builds $and filter."""
    from src.agents.tools.rag_tools import semantic_search

    with patch(_RETRIEVER, return_value=[]) as mock_ss:
        await semantic_search("query", course_id="C001", chapter="ch1")

    call_kwargs = mock_ss.call_args
    filters = call_kwargs[1]["filters"]
    assert "$and" in filters
    filter_keys = {list(cond.keys())[0] for cond in filters["$and"]}
    assert filter_keys == {"course_id", "chapter"}


@pytest.mark.asyncio
async def test_semantic_search_with_single_filter() -> None:
    """Search with only course_id builds simple filter (no $and)."""
    from src.agents.tools.rag_tools import semantic_search

    with patch(_RETRIEVER, return_value=[]) as mock_ss:
        await semantic_search("query", course_id="C001")

    call_kwargs = mock_ss.call_args
    filters = call_kwargs[1]["filters"]
    assert filters == {"course_id": "C001"}


@pytest.mark.asyncio
async def test_semantic_search_no_filters() -> None:
    """Search with no optional params passes filters=None."""
    from src.agents.tools.rag_tools import semantic_search

    with patch(_RETRIEVER, return_value=[]) as mock_ss:
        await semantic_search("something")

    call_kwargs = mock_ss.call_args
    assert call_kwargs[1]["filters"] is None


# ── graph_recommend ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_graph_recommend_basic() -> None:
    """Basic graph recommendation."""
    from src.agents.tools.rag_tools import graph_recommend

    mock_results = [
        {"resource_id": "R10", "score": 0.9, "metadata": {"type": "video"}},
    ]

    with patch(_GRAPH_REC, new_callable=AsyncMock, return_value=mock_results) as mock_gr:
        result = await graph_recommend(["TP001", "TP002"], limit=5)

    assert result == mock_results
    mock_gr.assert_awaited_once_with(["TP001", "TP002"], limit=5)


@pytest.mark.asyncio
async def test_graph_recommend_empty_input() -> None:
    """Graph recommend with empty IDs still calls underlying function."""
    from src.agents.tools.rag_tools import graph_recommend

    with patch(_GRAPH_REC, new_callable=AsyncMock, return_value=[]) as mock_gr:
        result = await graph_recommend([])

    assert result == []
    mock_gr.assert_awaited_once()

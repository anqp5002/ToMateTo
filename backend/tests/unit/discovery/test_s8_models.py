"""Verify Discovery and Assistant models register on the shared Base."""

from typing import cast

from sqlalchemy import CheckConstraint, Table
from sqlalchemy.dialects.postgresql import JSONB

from tomateto.service_kit.domain_base import Base
from tomateto.services.discovery.domain.chat import ChatMessage, ChatSession
from tomateto.services.discovery.domain.trending import (
    TrendingDishSnapshot,
    TrendingPostSnapshot,
    TrendingRun,
    TrendingTagSnapshot,
)


def test_models_use_shared_base_and_expected_tables() -> None:
    models = (
        ChatSession,
        ChatMessage,
        TrendingRun,
        TrendingPostSnapshot,
        TrendingDishSnapshot,
        TrendingTagSnapshot,
    )
    assert all(model.metadata is Base.metadata for model in models)
    assert {model.__tablename__ for model in models} == {
        "chat_sessions",
        "chat_messages",
        "trending_runs",
        "trending_post_snapshots",
        "trending_dish_snapshots",
        "trending_tag_snapshots",
    }
    assert isinstance(ChatMessage.__table__.c.post_draft.type, JSONB)


def test_relationships_stay_within_discovery_metadata() -> None:
    assert not ChatSession.__table__.c.user_id.foreign_keys
    assert not TrendingPostSnapshot.__table__.c.post_id.foreign_keys
    assert not TrendingDishSnapshot.__table__.c.dish_id.foreign_keys
    assert not TrendingTagSnapshot.__table__.c.tag_id.foreign_keys
    assert (
        next(iter(TrendingPostSnapshot.__table__.c.run_id.foreign_keys)).target_fullname
        == "trending_runs.id"
    )
    assert (
        next(iter(ChatMessage.__table__.c.session_id.foreign_keys)).target_fullname
        == "chat_sessions.id"
    )


def test_explicit_check_names_are_not_prefixed_twice() -> None:
    names = {
        constraint.name
        for table in (
            cast(Table, ChatSession.__table__),
            cast(Table, ChatMessage.__table__),
            cast(Table, TrendingRun.__table__),
        )
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert names == {
        "ck_chat_sessions_context",
        "ck_chat_sessions_end_time",
        "ck_chat_messages_role",
        "ck_chat_messages_status",
        "ck_chat_messages_reply",
        "ck_chat_messages_draft",
        "ck_chat_messages_processing",
        "ck_trending_runs_window",
    }


def test_required_columns_match_ddl() -> None:
    assert set(ChatSession.__table__.c.keys()) == {
        "id",
        "user_id",
        "context_json",
        "created_at",
        "ended_at",
    }
    assert set(ChatMessage.__table__.c.keys()) == {
        "id",
        "session_id",
        "reply_to_id",
        "role",
        "content",
        "status",
        "post_draft",
        "processing_version",
        "processing_expires_at",
        "created_at",
        "updated_at",
    }
    assert set(TrendingRun.__table__.c.keys()) == {
        "id",
        "window_start",
        "window_end",
        "formula_version",
        "published_at",
    }
    for model, key in (
        (TrendingPostSnapshot, "post_id"),
        (TrendingDishSnapshot, "dish_id"),
        (TrendingTagSnapshot, "tag_id"),
    ):
        assert set(model.__table__.c.keys()) == {"run_id", key, "score"}


def test_snapshot_foreign_key_delete_rules() -> None:
    for model in (TrendingPostSnapshot, TrendingDishSnapshot, TrendingTagSnapshot):
        assert next(iter(model.__table__.c.run_id.foreign_keys)).ondelete == "CASCADE"
    assert next(iter(ChatMessage.__table__.c.session_id.foreign_keys)).ondelete == "CASCADE"

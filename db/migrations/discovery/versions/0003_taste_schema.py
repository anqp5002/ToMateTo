"""Discovery taste schema: profile, evidence, snapshot, events, bias, drafts (H2/H4/D2/D4)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0003_taste_schema"
down_revision = "0002_discovery_seeds"
branch_labels = None
depends_on = None

_AXES_CHECK = "axis IN ('SPICY','SWEET','SALTY','SOUR','RICH')"


def upgrade() -> None:
    """Create Discovery-owned taste tables with non-null keys and zero cross-service FKs."""
    op.create_table(
        "taste_profile",
        sa.Column("owner_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column(
            "revision", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("last_request_id", sa.Text(), nullable=True),
        sa.Column("last_payload_hash", sa.Text(), nullable=True),
        sa.Column("last_response_json", pg.JSONB, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("owner_id", name="pk_taste_profile"),
        sa.CheckConstraint("revision >= 0", name="ck_taste_profile_revision"),
    )

    op.create_table(
        "taste_preference",
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("axis", sa.Text(), nullable=False),
        sa.Column("target", sa.Integer(), nullable=False),
        sa.Column("weight", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("owner_id", "axis", name="pk_taste_preference"),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["taste_profile.owner_id"],
            name="fk_taste_preference_owner",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(_AXES_CHECK, name="ck_taste_preference_axis"),
        sa.CheckConstraint("target BETWEEN 0 AND 4", name="ck_taste_preference_target"),
        sa.CheckConstraint("weight BETWEEN 1 AND 3", name="ck_taste_preference_weight"),
    )

    op.create_table(
        "taste_evidence",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("content_revision", sa.Integer(), nullable=False),
        sa.Column("segment_id", sa.Text(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_id", sa.BigInteger(), nullable=False),
        sa.Column("axis", sa.Text(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("author_id", sa.BigInteger(), nullable=True),
        sa.Column("present", sa.Boolean(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=True),
        sa.Column("expected_level", sa.Double(), nullable=True),
        sa.Column("sentiment", sa.Text(), nullable=True),
        sa.Column(
            "level_needs_review",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "sentiment_needs_review",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("presence_score", sa.Double(), nullable=False),
        sa.Column("level_score", sa.Double(), nullable=True),
        sa.Column("sentiment_score", sa.Double(), nullable=True),
        sa.Column(
            "review_status",
            sa.Text(),
            server_default=sa.text("'ACCEPTED'"),
            nullable=False,
        ),
        sa.Column(
            "trusted", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_taste_evidence"),
        sa.UniqueConstraint(
            "source_id",
            "content_revision",
            "segment_id",
            "dish_id",
            "axis",
            "model_version",
            name="uq_taste_evidence_logical",
        ),
        sa.CheckConstraint(_AXES_CHECK, name="ck_taste_evidence_axis"),
        sa.CheckConstraint("content_revision >= 1", name="ck_taste_evidence_revision"),
        sa.CheckConstraint(
            "source_kind IN ('AUTHOR','TASTING','MODEL')",
            name="ck_taste_evidence_source_kind",
        ),
        sa.CheckConstraint(
            "level IS NULL OR level BETWEEN 0 AND 4",
            name="ck_taste_evidence_level",
        ),
        sa.CheckConstraint(
            "review_status IN ('ACCEPTED','PENDING_REVIEW','REJECTED')",
            name="ck_taste_evidence_review_status",
        ),
    )
    op.create_index(
        "ix_taste_evidence_post_rev",
        "taste_evidence",
        ["post_id", "content_revision", "axis"],
        unique=False,
    )

    op.create_table(
        "taste_snapshot",
        sa.Column("snapshot_id", sa.Text(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("content_revision", sa.Integer(), nullable=False),
        sa.Column("axis", sa.Text(), nullable=False),
        sa.Column("dish_id", sa.BigInteger(), nullable=False),
        sa.Column("restaurant_id", sa.BigInteger(), nullable=True),
        sa.Column("recipe_version", sa.Text(), nullable=True),
        sa.Column("mean_level", sa.Double(), nullable=False),
        sa.Column(
            "trusted", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "sample_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "effective_n", sa.Double(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("std_dev", sa.Double(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "snapshot_id",
            "post_id",
            "content_revision",
            "axis",
            name="pk_taste_snapshot",
        ),
        sa.CheckConstraint(_AXES_CHECK, name="ck_taste_snapshot_axis"),
        sa.CheckConstraint("mean_level BETWEEN 0 AND 4", name="ck_taste_snapshot_mean"),
    )
    op.create_index(
        "ix_taste_snapshot_lookup",
        "taste_snapshot",
        ["snapshot_id", "post_id"],
        unique=False,
    )

    op.create_table(
        "taste_exposure",
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column(
            "position", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("strategy", sa.Text(), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=False),
        sa.Column("snapshot_id", sa.Text(), nullable=True),
        sa.Column("recipe_version", sa.Text(), nullable=True),
        sa.Column(
            "content_revision",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("token_hash", name="pk_taste_exposure"),
        sa.CheckConstraint(
            "surface IN ('FEED','SEARCH','NEARBY','DETAIL')",
            name="ck_taste_exposure_surface",
        ),
    )
    op.create_index(
        "ix_taste_exposure_owner_post",
        "taste_exposure",
        ["owner_id", "post_id", "expires_at"],
        unique=False,
    )

    op.create_table(
        "taste_event",
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("draft_id", sa.Text(), nullable=True),
        sa.Column("axis", sa.Text(), nullable=True),
        sa.Column("perceived_level", sa.Integer(), nullable=True),
        sa.Column("payload_hash", sa.Text(), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("owner_id", "event_id", name="pk_taste_event"),
        sa.CheckConstraint(
            "action IN ('IMPRESSION','NOT_INTERESTED','UNDO_HIDE','MATCH','MISMATCH',"
            "'JUST_RIGHT','TOO_HIGH','TOO_LOW','RATE_LEVEL')",
            name="ck_taste_event_action",
        ),
        sa.CheckConstraint(
            "axis IS NULL OR axis IN ('SPICY','SWEET','SALTY','SOUR','RICH')",
            name="ck_taste_event_axis",
        ),
        sa.CheckConstraint(
            "perceived_level IS NULL OR perceived_level BETWEEN 0 AND 4",
            name="ck_taste_event_perceived_level",
        ),
    )
    op.create_index(
        "ix_taste_event_owner_post_time",
        "taste_event",
        ["owner_id", "post_id", "received_at"],
        unique=False,
    )

    op.create_table(
        "taste_hide",
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "hidden_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "server_seq", sa.BigInteger(), sa.Identity(always=False), nullable=False
        ),
        sa.PrimaryKeyConstraint("owner_id", "post_id", name="pk_taste_hide"),
    )

    op.create_table(
        "taste_user_bias",
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("axis", sa.Text(), nullable=False),
        sa.Column("bias_version", sa.Text(), nullable=False),
        sa.Column(
            "bias_value", sa.Double(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "shared_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "lambda_param", sa.Double(), server_default=sa.text("5.0"), nullable=False
        ),
        sa.Column(
            "calibrated", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("validation_mae_before", sa.Double(), nullable=True),
        sa.Column("validation_mae_after", sa.Double(), nullable=True),
        sa.Column("data_cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "owner_id", "axis", "bias_version", name="pk_taste_user_bias"
        ),
        sa.CheckConstraint(_AXES_CHECK, name="ck_taste_user_bias_axis"),
        sa.CheckConstraint("shared_count >= 0", name="ck_taste_user_bias_shared"),
    )

    op.create_table(
        "taste_user_affinity",
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("dish_id", sa.BigInteger(), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=False),
        sa.Column("score", sa.Double(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "effective_signal_sum",
            sa.Double(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "session_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("last_signal_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "owner_id", "dish_id", "policy_version", name="pk_taste_user_affinity"
        ),
        sa.CheckConstraint(
            "session_count >= 0", name="ck_taste_user_affinity_sessions"
        ),
    )

    op.create_table(
        "taste_draft",
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("draft_id", sa.Text(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("content_revision", sa.Integer(), nullable=False),
        sa.Column("recipe_version", sa.Text(), nullable=False),
        sa.Column("axis", sa.Text(), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("original_step", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("feedback_action", sa.Text(), nullable=True),
        sa.Column("feedback_level", sa.Integer(), nullable=True),
        sa.Column("discarded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("discard_request_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("owner_id", "draft_id", name="pk_taste_draft"),
        sa.UniqueConstraint(
            "owner_id", "request_id", name="uq_taste_draft_owner_request"
        ),
        sa.CheckConstraint(_AXES_CHECK, name="ck_taste_draft_axis"),
        sa.CheckConstraint("step_index >= 0", name="ck_taste_draft_step_index"),
    )
    op.create_index(
        "ix_taste_draft_owner_post",
        "taste_draft",
        ["owner_id", "post_id", "recipe_version"],
        unique=False,
    )

    op.create_table(
        "taste_policy",
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("active_snapshot_id", sa.Text(), nullable=True),
        sa.Column("previous_version", sa.Text(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "metrics_json",
            pg.JSONB,
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("approved_by", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("version", name="pk_taste_policy"),
    )

    op.create_table(
        "taste_deactivated_users",
        sa.Column("user_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column(
            "deactivated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_taste_deactivated_users"),
    )


def downgrade() -> None:
    """Drop all Discovery taste tables in reverse dependency order."""
    op.drop_table("taste_deactivated_users")
    op.drop_table("taste_policy")
    op.drop_index("ix_taste_draft_owner_post", table_name="taste_draft")
    op.drop_table("taste_draft")
    op.drop_table("taste_user_affinity")
    op.drop_table("taste_user_bias")
    op.drop_table("taste_hide")
    op.drop_index("ix_taste_event_owner_post_time", table_name="taste_event")
    op.drop_table("taste_event")
    op.drop_index("ix_taste_exposure_owner_post", table_name="taste_exposure")
    op.drop_table("taste_exposure")
    op.drop_index("ix_taste_snapshot_lookup", table_name="taste_snapshot")
    op.drop_table("taste_snapshot")
    op.drop_index("ix_taste_evidence_post_rev", table_name="taste_evidence")
    op.drop_table("taste_evidence")
    op.drop_table("taste_preference")
    op.drop_table("taste_profile")

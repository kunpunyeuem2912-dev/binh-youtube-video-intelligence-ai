"""initial schema (18 bảng, 12 enum)

Revision ID: 0001
Revises: 
Create Date: 2026-12-18 01:47:35.361351
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ENUM_TYPES = (
    "tenant_plan",
    "membership_role",
    "analysis_mode",
    "data_mode",
    "analysis_status",
    "agent_key",
    "agent_run_status",
    "evidence_source",
    "channel_source",
    "report_format",
    "usage_kind",
    "job_status",
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.create_table('tenants',
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('slug', sa.String(length=80), nullable=False),
    sa.Column('plan', sa.Enum('free', name='tenant_plan'), server_default=sa.text("'free'"), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'active'"), nullable=False),
    sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active','suspended')", name=op.f('ck_tenants_status_allowed')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tenants')),
    sa.UniqueConstraint('slug', name=op.f('uq_tenants_slug'))
    )
    op.create_table('users',
    sa.Column('email', postgresql.CITEXT(), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=True),
    sa.Column('full_name', sa.String(length=120), nullable=True),
    sa.Column('locale', sa.String(length=10), server_default=sa.text("'vi'"), nullable=False),
    sa.Column('is_email_verified', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('is_platform_admin', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'active'"), nullable=False),
    sa.Column('failed_login_count', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active','locked','deleted')", name=op.f('ck_users_status_allowed')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email'))
    )
    op.create_table('audit_logs',
    sa.Column('tenant_id', sa.UUID(), nullable=True),
    sa.Column('actor_user_id', sa.UUID(), nullable=True),
    sa.Column('action', sa.String(length=64), nullable=False),
    sa.Column('resource_type', sa.String(length=40), nullable=True),
    sa.Column('resource_id', sa.UUID(), nullable=True),
    sa.Column('ip_hash', sa.String(length=64), nullable=True),
    sa.Column('user_agent_hash', sa.String(length=64), nullable=True),
    sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], name=op.f('fk_audit_logs_actor_user_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_audit_logs_tenant_id_tenants'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_logs'))
    )
    op.create_index('idx_audit_logs_tenant_created', 'audit_logs', ['tenant_id', 'created_at'], unique=False)
    op.create_table('background_jobs',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.String(length=40), nullable=False),
    sa.Column('status', sa.Enum('queued', 'running', 'succeeded', 'failed', 'cancelled', name='job_status'), server_default=sa.text("'queued'"), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('attempts', sa.SmallInteger(), server_default=sa.text('0'), nullable=False),
    sa.Column('max_attempts', sa.SmallInteger(), server_default=sa.text('3'), nullable=False),
    sa.Column('run_after', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('locked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('locked_by', sa.String(length=80), nullable=True),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_background_jobs_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_background_jobs'))
    )
    op.create_index('idx_jobs_claim', 'background_jobs', ['status', 'run_after'], unique=False)
    op.create_index('idx_jobs_tenant', 'background_jobs', ['tenant_id'], unique=False)
    op.create_table('invitations',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('email', postgresql.CITEXT(), nullable=False),
    sa.Column('role', sa.Enum('owner', 'admin', 'analyst', 'viewer', name='membership_role'), server_default=sa.text("'viewer'"), nullable=False),
    sa.Column('token_hash', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'pending'"), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('pending','accepted','revoked','expired')", name=op.f('ck_invitations_status_allowed')),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_invitations_created_by_users')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_invitations_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_invitations')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_invitations_token_hash'))
    )
    op.create_index('idx_invitations_tenant', 'invitations', ['tenant_id'], unique=False)
    op.create_index('uq_invitations_pending', 'invitations', ['tenant_id', 'email'], unique=True, postgresql_where=sa.text("status = 'pending'"))
    op.create_table('memberships',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('role', sa.Enum('owner', 'admin', 'analyst', 'viewer', name='membership_role'), server_default=sa.text("'viewer'"), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'active'"), nullable=False),
    sa.Column('invited_by', sa.UUID(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('active','invited','disabled')", name=op.f('ck_memberships_status_allowed')),
    sa.ForeignKeyConstraint(['invited_by'], ['users.id'], name=op.f('fk_memberships_invited_by_users')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_memberships_tenant_id_tenants'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_memberships_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_memberships')),
    sa.UniqueConstraint('tenant_id', 'user_id', name='uq_memberships_tenant_id_user_id')
    )
    op.create_index('idx_memberships_tenant', 'memberships', ['tenant_id'], unique=False)
    op.create_index('idx_memberships_user', 'memberships', ['user_id'], unique=False)
    op.create_table('oauth_connections',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('provider', sa.String(length=20), server_default=sa.text("'google'"), nullable=False),
    sa.Column('provider_account_id', sa.String(length=120), nullable=False),
    sa.Column('scopes', postgresql.ARRAY(sa.Text()), nullable=False),
    sa.Column('access_token_enc', sa.LargeBinary(), nullable=False),
    sa.Column('refresh_token_enc', sa.LargeBinary(), nullable=True),
    sa.Column('token_key_id', sa.String(length=32), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_oauth_connections_tenant_id_tenants'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_oauth_connections_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_oauth_connections')),
    sa.UniqueConstraint('tenant_id', 'user_id', 'provider', name='uq_oauth_connections_tenant_user_provider')
    )
    op.create_index('idx_oauth_connections_tenant', 'oauth_connections', ['tenant_id'], unique=False)
    op.create_table('refresh_tokens',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('token_hash', sa.Text(), nullable=False),
    sa.Column('family_id', sa.UUID(), nullable=False),
    sa.Column('issued_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('revoked_reason', sa.String(length=40), nullable=True),
    sa.Column('ip_hash', sa.String(length=64), nullable=True),
    sa.Column('user_agent_hash', sa.String(length=64), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_refresh_tokens_tenant_id_tenants'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_refresh_tokens_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_refresh_tokens')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_refresh_tokens_token_hash'))
    )
    op.create_index('idx_refresh_tokens_family', 'refresh_tokens', ['family_id'], unique=False)
    op.create_index('idx_refresh_tokens_tenant', 'refresh_tokens', ['tenant_id'], unique=False)
    op.create_index('idx_refresh_tokens_user', 'refresh_tokens', ['user_id'], unique=False)
    op.create_table('channels',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('youtube_channel_id', sa.String(length=32), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('handle', sa.String(length=80), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('thumbnail_url', sa.Text(), nullable=True),
    sa.Column('subscriber_count', sa.BigInteger(), nullable=True),
    sa.Column('video_count', sa.BigInteger(), nullable=True),
    sa.Column('view_count', sa.BigInteger(), nullable=True),
    sa.Column('is_owned', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('oauth_connection_id', sa.UUID(), nullable=True),
    sa.Column('source', sa.Enum('public_api', 'analytics_api', name='channel_source'), server_default=sa.text("'public_api'"), nullable=False),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['oauth_connection_id'], ['oauth_connections.id'], name=op.f('fk_channels_oauth_connection_id_oauth_connections'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_channels_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_channels')),
    sa.UniqueConstraint('tenant_id', 'youtube_channel_id', name='uq_channels_tenant_youtube_channel')
    )
    op.create_index('idx_channels_tenant', 'channels', ['tenant_id'], unique=False)
    op.create_table('videos',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('youtube_video_id', sa.String(length=16), nullable=False),
    sa.Column('channel_id', sa.UUID(), nullable=True),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('duration_seconds', sa.Integer(), nullable=True),
    sa.Column('tags', postgresql.ARRAY(sa.Text()), nullable=True),
    sa.Column('category_id', sa.String(length=10), nullable=True),
    sa.Column('default_language', sa.String(length=10), nullable=True),
    sa.Column('thumbnail_url', sa.Text(), nullable=True),
    sa.Column('privacy_status', sa.String(length=20), nullable=True),
    sa.Column('first_seen_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['channel_id'], ['channels.id'], name=op.f('fk_videos_channel_id_channels'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_videos_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_videos')),
    sa.UniqueConstraint('tenant_id', 'youtube_video_id', name='uq_videos_tenant_youtube_video')
    )
    op.create_index('idx_videos_tenant', 'videos', ['tenant_id'], unique=False)
    op.create_table('analyses',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('mode', sa.Enum('video_public', 'channel_owned', 'competitor', name='analysis_mode'), nullable=False),
    sa.Column('data_mode', sa.Enum('live', 'mock', name='data_mode'), server_default=sa.text("'live'"), nullable=False),
    sa.Column('status', sa.Enum('queued', 'planning', 'running', 'synthesizing', 'completed', 'failed', 'cancelled', name='analysis_status'), server_default=sa.text("'queued'"), nullable=False),
    sa.Column('target_video_id', sa.UUID(), nullable=True),
    sa.Column('target_channel_id', sa.UUID(), nullable=True),
    sa.Column('competitor_channel_ids', postgresql.ARRAY(sa.UUID()), nullable=True),
    sa.Column('params', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('plan', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('partial', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('error_code', sa.String(length=64), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("mode <> 'channel_owned' OR target_channel_id IS NOT NULL", name=op.f('ck_analyses_channel_owned_requires_channel')),
    sa.CheckConstraint("mode <> 'competitor' OR (competitor_channel_ids IS NOT NULL AND array_length(competitor_channel_ids, 1) > 0)", name=op.f('ck_analyses_competitor_requires_channels')),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_analyses_created_by_users')),
    sa.ForeignKeyConstraint(['target_channel_id'], ['channels.id'], name=op.f('fk_analyses_target_channel_id_channels'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['target_video_id'], ['videos.id'], name=op.f('fk_analyses_target_video_id_videos'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_analyses_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_analyses'))
    )
    op.create_index('idx_analyses_status', 'analyses', ['status'], unique=False)
    op.create_index('idx_analyses_tenant_created', 'analyses', ['tenant_id', 'created_at'], unique=False)
    op.create_table('transcripts',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('video_id', sa.UUID(), nullable=False),
    sa.Column('language', sa.String(length=10), server_default=sa.text("'vi'"), nullable=False),
    sa.Column('format', sa.String(length=10), nullable=False),
    sa.Column('storage_path', sa.Text(), nullable=False),
    sa.Column('source', sa.String(length=20), server_default=sa.text("'user_upload'"), nullable=False),
    sa.Column('uploaded_by', sa.UUID(), nullable=False),
    sa.Column('word_count', sa.Integer(), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("format IN ('srt','vtt','plain')", name=op.f('ck_transcripts_format_allowed')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_transcripts_tenant_id_tenants'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'], name=op.f('fk_transcripts_uploaded_by_users')),
    sa.ForeignKeyConstraint(['video_id'], ['videos.id'], name=op.f('fk_transcripts_video_id_videos'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_transcripts')),
    sa.UniqueConstraint('video_id', 'language', 'format', name='uq_transcripts_video_language_format')
    )
    op.create_index('idx_transcripts_tenant', 'transcripts', ['tenant_id'], unique=False)
    op.create_table('video_metrics_snapshots',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('video_id', sa.UUID(), nullable=False),
    sa.Column('captured_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('view_count', sa.BigInteger(), nullable=True),
    sa.Column('like_count', sa.BigInteger(), nullable=True),
    sa.Column('comment_count', sa.BigInteger(), nullable=True),
    sa.Column('favorite_count', sa.BigInteger(), nullable=True),
    sa.Column('source', sa.Enum('youtube_data_api', 'youtube_analytics_api', 'user_upload', 'derived', 'manual', name='evidence_source'), server_default=sa.text("'youtube_data_api'"), nullable=False),
    sa.Column('raw', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_video_metrics_snapshots_tenant_id_tenants'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['video_id'], ['videos.id'], name=op.f('fk_video_metrics_snapshots_video_id_videos'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_video_metrics_snapshots')),
    sa.UniqueConstraint('video_id', 'captured_at', 'source', name='uq_snapshot_video_captured_source')
    )
    op.create_index('idx_snapshots_tenant', 'video_metrics_snapshots', ['tenant_id'], unique=False)
    op.create_table('agent_runs',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('analysis_id', sa.UUID(), nullable=False),
    sa.Column('agent_key', sa.Enum('master_director', 'video_intelligence', 'hook_analyst', 'retention_analyst', 'viral_title', 'seo_specialist', 'thumbnail_expert', 'cta_engagement', 'analytics_detective', 'competitor_intelligence', 'content_strategist', name='agent_key'), nullable=False),
    sa.Column('step_no', sa.SmallInteger(), nullable=False),
    sa.Column('status', sa.Enum('pending', 'running', 'succeeded', 'failed', 'skipped', name='agent_run_status'), server_default=sa.text("'pending'"), nullable=False),
    sa.Column('attempt', sa.SmallInteger(), server_default=sa.text('1'), nullable=False),
    sa.Column('skip_reason', sa.String(length=64), nullable=True),
    sa.Column('error_code', sa.String(length=64), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('tokens_in', sa.Integer(), nullable=True),
    sa.Column('tokens_out', sa.Integer(), nullable=True),
    sa.Column('duration_ms', sa.Integer(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['analysis_id'], ['analyses.id'], name=op.f('fk_agent_runs_analysis_id_analyses'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_agent_runs_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_runs')),
    sa.UniqueConstraint('analysis_id', 'step_no', 'attempt', name='uq_agent_runs_analysis_step_attempt')
    )
    op.create_index('idx_agent_runs_analysis', 'agent_runs', ['analysis_id'], unique=False)
    op.create_index('idx_agent_runs_tenant', 'agent_runs', ['tenant_id'], unique=False)
    op.create_table('evidence_items',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('analysis_id', sa.UUID(), nullable=False),
    sa.Column('source_type', sa.Enum('youtube_data_api', 'youtube_analytics_api', 'user_upload', 'derived', 'manual', name='evidence_source'), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=True),
    sa.Column('api_method', sa.String(length=64), nullable=True),
    sa.Column('api_params', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('retrieved_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('excerpt', sa.Text(), nullable=True),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('checksum', sa.String(length=64), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['analysis_id'], ['analyses.id'], name=op.f('fk_evidence_items_analysis_id_analyses'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_evidence_items_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_evidence_items'))
    )
    op.create_index('idx_evidence_analysis', 'evidence_items', ['analysis_id'], unique=False)
    op.create_index('idx_evidence_tenant', 'evidence_items', ['tenant_id'], unique=False)
    op.create_table('reports',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('analysis_id', sa.UUID(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('format', sa.Enum('markdown', 'json', 'pdf', name='report_format'), server_default=sa.text("'markdown'"), nullable=False),
    sa.Column('status', sa.String(length=20), server_default=sa.text("'ready'"), nullable=False),
    sa.Column('storage_path', sa.Text(), nullable=True),
    sa.Column('watermark', sa.String(length=10), server_default=sa.text("'none'"), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('pending','ready','failed')", name=op.f('ck_reports_status_allowed')),
    sa.CheckConstraint("watermark IN ('none','mock')", name=op.f('ck_reports_watermark_allowed')),
    sa.ForeignKeyConstraint(['analysis_id'], ['analyses.id'], name=op.f('fk_reports_analysis_id_analyses'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_reports_created_by_users')),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_reports_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reports'))
    )
    op.create_index('idx_reports_tenant_created', 'reports', ['tenant_id', 'created_at'], unique=False)
    op.create_table('usage_ledger',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('analysis_id', sa.UUID(), nullable=True),
    sa.Column('kind', sa.Enum('youtube_unit', 'llm_token_in', 'llm_token_out', 'analysis_run', name='usage_kind'), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('unit', sa.String(length=20), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=True),
    sa.Column('model', sa.String(length=80), nullable=True),
    sa.Column('occurred_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['analysis_id'], ['analyses.id'], name=op.f('fk_usage_ledger_analysis_id_analyses'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_usage_ledger_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_usage_ledger'))
    )
    op.create_index('idx_usage_tenant_time', 'usage_ledger', ['tenant_id', 'occurred_at'], unique=False)
    op.create_table('agent_artifacts',
    sa.Column('tenant_id', sa.UUID(), nullable=False),
    sa.Column('analysis_id', sa.UUID(), nullable=False),
    sa.Column('agent_run_id', sa.UUID(), nullable=False),
    sa.Column('agent_key', sa.Enum('master_director', 'video_intelligence', 'hook_analyst', 'retention_analyst', 'viral_title', 'seo_specialist', 'thumbnail_expert', 'cta_engagement', 'analytics_detective', 'competitor_intelligence', 'content_strategist', name='agent_key'), nullable=False),
    sa.Column('artifact_version', sa.String(length=10), server_default=sa.text("'1.0'"), nullable=False),
    sa.Column('data_mode', sa.Enum('live', 'mock', name='data_mode'), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('confidence_avg', sa.Numeric(precision=4, scale=3), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("payload->>'agent_key' = agent_key::text", name=op.f('ck_agent_artifacts_agent_key_matches_payload')),
    sa.ForeignKeyConstraint(['agent_run_id'], ['agent_runs.id'], name=op.f('fk_agent_artifacts_agent_run_id_agent_runs'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['analysis_id'], ['analyses.id'], name=op.f('fk_agent_artifacts_analysis_id_analyses'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], name=op.f('fk_agent_artifacts_tenant_id_tenants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_artifacts')),
    sa.UniqueConstraint('agent_run_id', name='uq_agent_artifacts_agent_run_id')
    )
    op.create_index('idx_agent_artifacts_analysis', 'agent_artifacts', ['analysis_id'], unique=False)
    op.create_index('idx_agent_artifacts_tenant', 'agent_artifacts', ['tenant_id'], unique=False)
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index('idx_agent_artifacts_tenant', table_name='agent_artifacts')
    op.drop_index('idx_agent_artifacts_analysis', table_name='agent_artifacts')
    op.drop_table('agent_artifacts')
    op.drop_index('idx_usage_tenant_time', table_name='usage_ledger')
    op.drop_table('usage_ledger')
    op.drop_index('idx_reports_tenant_created', table_name='reports')
    op.drop_table('reports')
    op.drop_index('idx_evidence_tenant', table_name='evidence_items')
    op.drop_index('idx_evidence_analysis', table_name='evidence_items')
    op.drop_table('evidence_items')
    op.drop_index('idx_agent_runs_tenant', table_name='agent_runs')
    op.drop_index('idx_agent_runs_analysis', table_name='agent_runs')
    op.drop_table('agent_runs')
    op.drop_index('idx_snapshots_tenant', table_name='video_metrics_snapshots')
    op.drop_table('video_metrics_snapshots')
    op.drop_index('idx_transcripts_tenant', table_name='transcripts')
    op.drop_table('transcripts')
    op.drop_index('idx_analyses_tenant_created', table_name='analyses')
    op.drop_index('idx_analyses_status', table_name='analyses')
    op.drop_table('analyses')
    op.drop_index('idx_videos_tenant', table_name='videos')
    op.drop_table('videos')
    op.drop_index('idx_channels_tenant', table_name='channels')
    op.drop_table('channels')
    op.drop_index('idx_refresh_tokens_user', table_name='refresh_tokens')
    op.drop_index('idx_refresh_tokens_tenant', table_name='refresh_tokens')
    op.drop_index('idx_refresh_tokens_family', table_name='refresh_tokens')
    op.drop_table('refresh_tokens')
    op.drop_index('idx_oauth_connections_tenant', table_name='oauth_connections')
    op.drop_table('oauth_connections')
    op.drop_index('idx_memberships_user', table_name='memberships')
    op.drop_index('idx_memberships_tenant', table_name='memberships')
    op.drop_table('memberships')
    op.drop_index('uq_invitations_pending', table_name='invitations', postgresql_where=sa.text("status = 'pending'"))
    op.drop_index('idx_invitations_tenant', table_name='invitations')
    op.drop_table('invitations')
    op.drop_index('idx_jobs_tenant', table_name='background_jobs')
    op.drop_index('idx_jobs_claim', table_name='background_jobs')
    op.drop_table('background_jobs')
    op.drop_index('idx_audit_logs_tenant_created', table_name='audit_logs')
    op.drop_table('audit_logs')
    op.drop_table('users')
    op.drop_table('tenants')
    for enum_name in ENUM_TYPES:
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")

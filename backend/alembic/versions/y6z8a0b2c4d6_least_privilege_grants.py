"""Replace nexara_app's blanket grants with explicit per-table grants.

a2b4c6d8e0f1 granted SELECT/INSERT/UPDATE/DELETE on ALL TABLES (plus
default privileges for future tables) to the app role. That also handed
nexara_app access to tables it never touches, including alembic_version
and the dormant webauthn_credentials table.

This migration:
  * revokes the blanket table/sequence grants and the default table
    privileges (future tables must be granted explicitly),
  * grants CRUD on the explicit list of application tables only,
  * drops the unused webauthn_credentials table (model deleted).

Revision ID: y6z8a0b2c4d6
Revises: v3w5x7y9z0b2
Create Date: 2026-12-28

"""

import sqlalchemy as sa
from alembic import op

revision = "y6z8a0b2c4d6"
down_revision = "v3w5x7y9z0b2"
branch_labels = None
depends_on = None

# Every table the FastAPI app legitimately reads/writes. Keep this list in
# sync when adding a new model: migrations run as the owner role, so new
# tables are NOT auto-granted to nexara_app.
APP_TABLES = (
    "app_settings",
    "attachments",
    "blocks",
    "call_logs",
    "conversation_participants",
    "conversations",
    "device_trust",
    "devices",
    "friendships",
    "group_invite_links",
    "identity_key_pins",
    "message_pins",
    "message_reactions",
    "message_recipient_keys",
    "message_stars",
    "messages",
    "one_time_prekeys",
    "otp_codes",
    "push_subscriptions",
    "refresh_tokens",
    "signal_sessions",
    "signed_prekeys",
    "stories",
    "story_reactions",
    "story_views",
    "user_keys",
    "user_privacy_settings",
    "users",
)


def upgrade() -> None:

    bind = op.get_bind()

    bind.execute(sa.text("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM nexara_app"))
    bind.execute(sa.text("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM nexara_app"))
    bind.execute(
        sa.text("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM nexara_app")
    )

    for table in APP_TABLES:
        bind.execute(
            sa.text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{table} TO nexara_app")
        )
    bind.execute(sa.text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO nexara_app"))

    # Dormant since the WebAuthn model/repository were removed; no route or
    # client ever read or wrote it.
    bind.execute(sa.text("DROP TABLE IF EXISTS webauthn_credentials"))


def downgrade() -> None:
    # Restore the previous blanket access. webauthn_credentials is not
    # recreated: it was dormant and its schema lives in migration s4t6u8w0y2a4.
    bind = op.get_bind()
    bind.execute(
        sa.text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO nexara_app")
    )
    bind.execute(sa.text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO nexara_app"))
    bind.execute(
        sa.text(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO nexara_app"
        )
    )

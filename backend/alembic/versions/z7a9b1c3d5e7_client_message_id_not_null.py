"""make client_message_id non-nullable and dedupe index unconditional

Revision ID: z7a9b1c3d5e7
Revises: y6z8a0b2c4d6
Create Date: 2027-01-02 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "z7a9b1c3d5e7"
down_revision: str | Sequence[str] | None = "y6z8a0b2c4d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade():
    op.drop_index("uq_messages_client_dedupe", table_name="messages")

    # Existing rows predate the per-row client_message_id default.
    # The primary key is unique per row and fits String(64).
    op.execute(
        sa.text(
            "UPDATE messages SET client_message_id = CAST(id AS TEXT) "
            "WHERE client_message_id IS NULL"
        )
    )

    with op.batch_alter_table("messages") as batch_op:
        batch_op.alter_column(
            "client_message_id",
            existing_type=sa.String(64),
            nullable=False,
        )

    op.create_index(
        "uq_messages_client_dedupe",
        "messages",
        ["conversation_id", "sender_id", "client_message_id"],
        unique=True,
    )


def downgrade():
    op.drop_index("uq_messages_client_dedupe", table_name="messages")

    with op.batch_alter_table("messages") as batch_op:
        batch_op.alter_column(
            "client_message_id",
            existing_type=sa.String(64),
            nullable=True,
        )

    op.create_index(
        "uq_messages_client_dedupe",
        "messages",
        ["conversation_id", "sender_id", "client_message_id"],
        unique=True,
        postgresql_where=sa.text("client_message_id IS NOT NULL"),
        sqlite_where=sa.text("client_message_id IS NOT NULL"),
    )

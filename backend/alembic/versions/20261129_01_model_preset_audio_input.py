"""model_preset: add supports_audio_input (multimodal audio input)

Revision ID: 20261129_01
Revises: 20261128_01
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa


revision = "20261129_01"
down_revision = "20261128_01"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns("model_preset")}


def upgrade() -> None:
    # The app's startup migrations may already have applied this change.
    if "supports_audio_input" not in _columns():
        op.add_column(
            "model_preset",
            sa.Column(
                "supports_audio_input", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
        )


def downgrade() -> None:
    if "supports_audio_input" in _columns():
        op.drop_column("model_preset", "supports_audio_input")

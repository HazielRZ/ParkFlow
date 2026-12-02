"""poligonos normalizados y version de calibracion

Revision ID: d4f0c1b2a901
Revises: 92020a218810
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa


revision = "d4f0c1b2a901"
down_revision = "92020a218810"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("zones", sa.Column("reference_width", sa.Integer(), server_default="1280", nullable=False))
    op.add_column("zones", sa.Column("reference_height", sa.Integer(), server_default="720", nullable=False))
    op.add_column("zones", sa.Column("calibration_version", sa.Integer(), server_default="1", nullable=False))
    op.add_column("zones", sa.Column("normalized", sa.Boolean(), server_default=sa.text("true"), nullable=False))
    op.add_column("parking_spots", sa.Column("normalized", sa.Boolean(), server_default=sa.text("true"), nullable=False))

    op.create_check_constraint(
        "ck_zone_reference_size",
        "zones",
        "reference_width > 0 AND reference_height > 0",
    )
    op.create_check_constraint(
        "ck_zone_calibration_version",
        "zones",
        "calibration_version >= 1",
    )


def downgrade() -> None:
    op.drop_constraint("ck_zone_calibration_version", "zones", type="check")
    op.drop_constraint("ck_zone_reference_size", "zones", type="check")
    op.drop_column("parking_spots", "normalized")
    op.drop_column("zones", "normalized")
    op.drop_column("zones", "calibration_version")
    op.drop_column("zones", "reference_height")
    op.drop_column("zones", "reference_width")

"""purchase_attempt audit columns

Revision ID: 0002
Revises: 0001
Create Date: 2026-04-19
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("purchase_attempts") as batch:
        batch.add_column(sa.Column("card_exp_month", sa.Integer))
        batch.add_column(sa.Column("card_exp_year", sa.Integer))
        batch.add_column(sa.Column("card_brand", sa.String))
        batch.add_column(sa.Column("ship_name", sa.String))
        batch.add_column(sa.Column("ship_street_number", sa.String))


def downgrade() -> None:
    with op.batch_alter_table("purchase_attempts") as batch:
        batch.drop_column("ship_street_number")
        batch.drop_column("ship_name")
        batch.drop_column("card_brand")
        batch.drop_column("card_exp_year")
        batch.drop_column("card_exp_month")

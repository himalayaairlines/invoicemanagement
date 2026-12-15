"""total POB entered by the station

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flight_logs', sa.Column('pax_pob', sa.Integer(), nullable=True))
    op.create_check_constraint('ck_flight_pax_pob', 'flight_logs', "pax_pob IS NULL OR pax_pob BETWEEN 0 AND 999")


def downgrade() -> None:
    op.drop_constraint('ck_flight_pax_pob', 'flight_logs', type_='check')
    op.drop_column('flight_logs', 'pax_pob')

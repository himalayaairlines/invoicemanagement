"""CAAB passenger reconciliation: H9's and CAAB's figures entered by hand for a date

Revision ID: 0023
Revises: 0022
"""
from alembic import op
import sqlalchemy as sa

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None

INTS = ('h9_pob', 'h9_non_saarc', 'caab_total', 'caab_area1', 'caab_area2')
MONEY = ('billed_ow', 'billed_fatt', 'billed_bd', 'billed_p7p8')


def upgrade() -> None:
    for c in INTS:
        op.add_column('caab_rec_rows', sa.Column(c, sa.Integer()))
    for c in MONEY:
        op.add_column('caab_rec_rows', sa.Column(c, sa.Numeric(14, 2)))


def downgrade() -> None:
    for c in INTS + MONEY:
        op.drop_column('caab_rec_rows', c)

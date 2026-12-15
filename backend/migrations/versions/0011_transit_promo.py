"""transit passengers (DT), promotional period per flight

Revision ID: 0011
Revises: 0010
"""
from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flight_logs', sa.Column('pax_transit', sa.Integer(), nullable=True))
    op.create_check_constraint('ck_flight_pax_transit', 'flight_logs', "pax_transit IS NULL OR pax_transit BETWEEN 0 AND 999")
    op.add_column('flight_logs', sa.Column('promo_period', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.drop_constraint('ck_rate_adjustment_condition', 'rate_adjustments', type_='check')
    op.create_check_constraint('ck_rate_adjustment_condition', 'rate_adjustments',
                               "condition IN ('ALWAYS', 'CHARTER', 'VIP', 'ONE_LEG', 'PROMO', 'ATB_NO_LOAD', 'ATB_LOAD')")
    # The GBIA/PKR promotion is now ticked on the flights it applies to.
    op.execute("UPDATE rate_adjustments SET condition = 'PROMO', active = true WHERE code = 'PROMO_GBIA_PKR'")


def downgrade() -> None:
    op.execute("UPDATE rate_adjustments SET condition = 'ALWAYS', active = false WHERE condition = 'PROMO'")
    op.drop_constraint('ck_rate_adjustment_condition', 'rate_adjustments', type_='check')
    op.create_check_constraint('ck_rate_adjustment_condition', 'rate_adjustments',
                               "condition IN ('ALWAYS', 'CHARTER', 'VIP', 'ONE_LEG', 'ATB_NO_LOAD', 'ATB_LOAD')")
    op.drop_column('flight_logs', 'promo_period')
    op.drop_constraint('ck_flight_pax_transit', 'flight_logs', type_='check')
    op.drop_column('flight_logs', 'pax_transit')

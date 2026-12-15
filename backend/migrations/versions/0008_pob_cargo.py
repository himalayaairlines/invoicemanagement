"""passengers by nationality and cargo weight per flight; rates charged on those counts

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

SOURCES = "('', 'POB_NEPALI', 'POB_FOREIGN', 'POB_TOTAL', 'CARGO_KG')"


def upgrade() -> None:
    op.add_column('flight_logs', sa.Column('pax_nepali', sa.Integer(), nullable=True))
    op.add_column('flight_logs', sa.Column('pax_foreign', sa.Integer(), nullable=True))
    op.add_column('flight_logs', sa.Column('cargo_kg', sa.Numeric(10, 1), nullable=True))
    op.create_check_constraint('ck_flight_pob', 'flight_logs',
                               "(pax_nepali IS NULL OR pax_nepali BETWEEN 0 AND 999) AND (pax_foreign IS NULL OR pax_foreign BETWEEN 0 AND 999)")
    op.create_check_constraint('ck_flight_cargo', 'flight_logs', "cargo_kg IS NULL OR cargo_kg BETWEEN 0 AND 999999")
    # Where the charged quantity comes from: '' = the quantity recorded for the service.
    op.add_column('rate_versions', sa.Column('quantity_from', sa.String(12), server_default=sa.text("''"), nullable=False))
    op.create_check_constraint('ck_rate_quantity_from', 'rate_versions', f"quantity_from IN {SOURCES}")


def downgrade() -> None:
    op.drop_constraint('ck_rate_quantity_from', 'rate_versions', type_='check')
    op.drop_column('rate_versions', 'quantity_from')
    op.drop_constraint('ck_flight_cargo', 'flight_logs', type_='check')
    op.drop_constraint('ck_flight_pob', 'flight_logs', type_='check')
    for col in ('cargo_kg', 'pax_foreign', 'pax_nepali'):
        op.drop_column('flight_logs', col)

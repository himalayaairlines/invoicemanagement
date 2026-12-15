"""aircraft carry their MTOW (used when the flight has none typed); contracts say which invoice they are checked against (airport or ground handling);
a rate can take its quantity from the aircraft's MTOW (per 1,000 kg or part)

Revision ID: 0013
Revises: 0012
"""
from alembic import op
import sqlalchemy as sa

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('aircraft', sa.Column('mtow_kg', sa.Integer(), nullable=True))
    op.create_check_constraint('ck_aircraft_mtow', 'aircraft', "mtow_kg IS NULL OR (mtow_kg > 0 AND mtow_kg <= 700000)")
    # A320: 77,000 kg, the weight MATAR's landing fee is invoiced on. Other types are entered under Administration.
    op.execute("UPDATE aircraft SET mtow_kg = 77000 WHERE aircraft_type IN ('A320', 'A20N')")
    # A319: 70,000 kg, the weight behind the second landing rate (850.99) on the KLIA invoice.
    op.execute("UPDATE aircraft SET mtow_kg = 70000 WHERE aircraft_type = 'A319'")
    op.add_column('contracts', sa.Column('invoice_kind', sa.String(16), server_default=sa.text("''"), nullable=False))
    op.create_check_constraint('ck_contract_invoice_kind', 'contracts', "invoice_kind IN ('', 'AIRPORT', 'GROUND_HANDLING')")
    op.drop_constraint('ck_rate_quantity_from', 'rate_versions', type_='check')
    op.create_check_constraint('ck_rate_quantity_from', 'rate_versions',
                               "quantity_from IN ('', 'POB_NEPALI', 'POB_FOREIGN', 'POB_TOTAL', 'CARGO_KG', 'MTOW_T')")


def downgrade() -> None:
    op.execute("DELETE FROM rate_versions WHERE quantity_from = 'MTOW_T' AND status = 'DRAFT'")
    op.drop_constraint('ck_rate_quantity_from', 'rate_versions', type_='check')
    op.create_check_constraint('ck_rate_quantity_from', 'rate_versions',
                               "quantity_from IN ('', 'POB_NEPALI', 'POB_FOREIGN', 'POB_TOTAL', 'CARGO_KG')")
    op.drop_constraint('ck_contract_invoice_kind', 'contracts', type_='check')
    op.drop_column('contracts', 'invoice_kind')
    op.drop_constraint('ck_aircraft_mtow', 'aircraft', type_='check')
    op.drop_column('aircraft', 'mtow_kg')

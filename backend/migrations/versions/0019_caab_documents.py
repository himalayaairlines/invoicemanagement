"""Dhaka: several CAAB tax documents a month (the P7/P8 bill, the OW and FATT sheets, another invoice), each with its
lines as read so they can be corrected

Revision ID: 0019
Revises: 0018
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('tax_invoices', sa.Column('kind', sa.String(8), server_default='OTHER', nullable=False))
    op.add_column('tax_invoices', sa.Column('details', postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.drop_constraint('uq_tax_invoice', 'tax_invoices', type_='unique')
    op.create_unique_constraint('uq_tax_invoice', 'tax_invoices', ['station_id', 'month', 'kind'])


def downgrade() -> None:
    op.drop_constraint('uq_tax_invoice', 'tax_invoices', type_='unique')
    op.execute("DELETE FROM tax_invoices WHERE kind <> 'OTHER'")
    op.create_unique_constraint('uq_tax_invoice', 'tax_invoices', ['station_id', 'month'])
    op.drop_column('tax_invoices', 'details')
    op.drop_column('tax_invoices', 'kind')

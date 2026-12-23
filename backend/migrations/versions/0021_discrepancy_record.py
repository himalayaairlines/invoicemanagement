"""Discrepancy record: every discrepancy raised with an airport, handling agent or authority, with the expected credit
note and what came of it; and the exchange rates the record's dashboard converts to USD with

Revision ID: 0021
Revises: 0020
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'discrepancy_records',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('date_raised', sa.Date(), nullable=False),
        sa.Column('raised_to', sa.String(80), nullable=False),
        sa.Column('station_code', sa.String(3), server_default='', nullable=False),
        sa.Column('discrepancy', sa.Text(), nullable=False),
        sa.Column('action_taken', sa.String(300), server_default='', nullable=False),
        sa.Column('status', sa.String(12), server_default='PENDING', nullable=False),
        sa.Column('outcome', sa.String(20), server_default='OPEN', nullable=False),
        sa.Column('currency', sa.String(3), server_default='', nullable=False),
        sa.Column('expected_amount', sa.Numeric(14, 2)),
        sa.Column('expected_text', sa.String(120), server_default='', nullable=False),
        sa.Column('recovered_amount', sa.Numeric(14, 2)),
        sa.Column('credit_note', sa.Text(), server_default='', nullable=False),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('PENDING','DONE')", name='ck_discrepancy_record_status'),
    )
    op.create_index('ix_discrepancy_records_date', 'discrepancy_records', ['date_raised'])
    op.create_table(
        'fx_rates',
        sa.Column('currency', sa.String(3), primary_key=True),
        sa.Column('per_usd', sa.Numeric(14, 6), nullable=False),
        sa.Column('source', sa.String(200), server_default='', nullable=False),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    rates = sa.table('fx_rates', sa.column('currency', sa.String), sa.column('per_usd', sa.Numeric), sa.column('source', sa.String))
    op.bulk_insert(rates, [
        {"currency": "USD", "per_usd": 1, "source": "base"},
        {"currency": "AED", "per_usd": 3.6725, "source": "pegged"},
        {"currency": "QAR", "per_usd": 3.64, "source": "pegged"},
        {"currency": "SAR", "per_usd": 3.75, "source": "pegged"},
        {"currency": "NPR", "per_usd": 148.13, "source": "Nepal Rastra Bank buying rate, 11 Dec 2026"},
        {"currency": "MYR", "per_usd": 4.13, "source": "market rate, 10 Dec 2026"},
        {"currency": "BDT", "per_usd": 122.0, "source": "approximate, Dec 2026: check"},
    ])


def downgrade() -> None:
    op.drop_table('fx_rates')
    op.drop_index('ix_discrepancy_records_date', 'discrepancy_records')
    op.drop_table('discrepancy_records')

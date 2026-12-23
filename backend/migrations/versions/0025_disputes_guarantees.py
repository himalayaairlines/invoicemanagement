"""Invoice disputes and credit notes; the bank guarantee held under an agreement

Revision ID: 0025
Revises: 0024
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('contracts', sa.Column('guarantee_until', sa.Date()))
    op.add_column('contracts', sa.Column('guarantee_note', sa.String(200), server_default=sa.text("''"), nullable=False))
    op.create_table(
        'invoice_disputes',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('upload_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('summary_uploads.id', ondelete='CASCADE'), nullable=False),
        sa.Column('station_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('stations.id'), nullable=False),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('invoice_no', sa.String(60), server_default=sa.text("''"), nullable=False),
        sa.Column('line', sa.String(200), nullable=False),
        sa.Column('currency', sa.String(3), server_default=sa.text("''"), nullable=False),
        sa.Column('amount', sa.Numeric(14, 2), nullable=False),
        sa.Column('reason', sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column('status', sa.String(10), server_default=sa.text("'OPEN'"), nullable=False),
        sa.Column('raised_on', sa.Date()),
        sa.Column('agent_reply', sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column('credit_note_no', sa.String(60), server_default=sa.text("''"), nullable=False),
        sa.Column('credit_amount', sa.Numeric(14, 2)),
        sa.Column('credit_date', sa.Date()),
        sa.Column('created_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id')),
        sa.Column('updated_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('OPEN','RAISED','ACCEPTED','CREDITED','REJECTED','WITHDRAWN')", name='ck_dispute_status'),
        sa.CheckConstraint("amount > 0", name='ck_dispute_amount'),
    )
    op.create_index('ix_invoice_disputes_upload_id', 'invoice_disputes', ['upload_id'])
    op.create_index('ix_invoice_disputes_station_id', 'invoice_disputes', ['station_id'])


def downgrade() -> None:
    op.drop_table('invoice_disputes')
    op.drop_column('contracts', 'guarantee_note')
    op.drop_column('contracts', 'guarantee_until')

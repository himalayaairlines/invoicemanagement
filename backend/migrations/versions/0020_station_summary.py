"""Station summary: the handling agent's invoices uploaded to reconcile with the flight log (Dubai: dnata), and the
explanations typed for each difference

Revision ID: 0020
Revises: 0019
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'summary_uploads',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('station_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('stations.id'), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('invoice_no', sa.String(60), server_default='', nullable=False),
        sa.Column('period_from', sa.Date(), nullable=False),
        sa.Column('period_to', sa.Date(), nullable=False),
        sa.Column('data', postgresql.JSONB(), nullable=False),
        sa.Column('warnings', postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('file_name', sa.String(200), server_default='', nullable=False),
        sa.Column('uploaded_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_summary_uploads_station', 'summary_uploads', ['station_id', 'kind', 'period_from'])
    op.create_table(
        'summary_notes',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('station_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('stations.id'), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('line_key', sa.String(200), nullable=False),
        sa.Column('date_from', sa.Date(), nullable=False),
        sa.Column('date_to', sa.Date(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('station_id', 'kind', 'line_key', 'date_from', 'date_to', name='uq_summary_note'),
    )


def downgrade() -> None:
    op.drop_table('summary_notes')
    op.drop_index('ix_summary_uploads_station', 'summary_uploads')
    op.drop_table('summary_uploads')

"""DAC tax invoice verification: the SAARC passengers as entered by the station, the monthly CAAB tax invoice, and the
resolution status of each discrepancy

Revision ID: 0016
Revises: 0015
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flight_logs', sa.Column('pax_saarc', sa.Integer(), nullable=True))
    op.create_table(
        'tax_invoices',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('station_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('stations.id'), nullable=False),
        sa.Column('month', sa.Date(), nullable=False),
        sa.Column('invoice_no', sa.String(60), server_default='', nullable=False),
        sa.Column('rows', postgresql.JSONB(), nullable=False),
        sa.Column('warnings', postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('file_name', sa.String(200), server_default='', nullable=False),
        sa.Column('uploaded_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.UniqueConstraint('station_id', 'month', name='uq_tax_invoice'),
    )
    op.create_table(
        'discrepancy_reviews',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('station_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('stations.id'), nullable=False),
        sa.Column('month', sa.Date(), nullable=False),
        sa.Column('key', sa.String(160), nullable=False),
        sa.Column('status', sa.String(14), server_default='OPEN', nullable=False),
        sa.Column('note', sa.String(500), server_default='', nullable=False),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.UniqueConstraint('station_id', 'month', 'key', name='uq_discrepancy_review'),
        sa.CheckConstraint("status IN ('OPEN', 'INVESTIGATING', 'RESOLVED', 'ACCEPTED')", name='ck_discrepancy_status'),
    )


def downgrade() -> None:
    op.drop_table('discrepancy_reviews')
    op.drop_table('tax_invoices')
    op.drop_column('flight_logs', 'pax_saarc')

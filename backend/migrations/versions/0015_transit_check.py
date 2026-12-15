"""Transit check: transit passengers by onward sector on a flight, and the imported H9 transit and POB reports

Revision ID: 0015
Revises: 0014
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flight_logs', sa.Column('transit_sectors', postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.create_table(
        'transit_imports',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('station_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('stations.id'), nullable=False),
        sa.Column('month', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('rows', postgresql.JSONB(), nullable=False),
        sa.Column('warnings', postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('file_name', sa.String(200), server_default='', nullable=False),
        sa.Column('uploaded_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.UniqueConstraint('station_id', 'month', 'kind', name='uq_transit_import'),
        sa.CheckConstraint("kind IN ('TRANSIT', 'POB')", name='ck_transit_import_kind'),
    )


def downgrade() -> None:
    op.drop_table('transit_imports')
    op.drop_column('flight_logs', 'transit_sectors')

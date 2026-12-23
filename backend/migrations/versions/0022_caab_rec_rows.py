"""CAAB passenger reconciliation (Dhaka): per date, the station's changes to the flight log's figures for the
reconciliation, its remarks and its verification

Revision ID: 0022
Revises: 0021
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'caab_rec_rows',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('station_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('stations.id'), nullable=False),
        sa.Column('month', sa.Date(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('sys_pob', sa.Integer()),
        sa.Column('sys_non_saarc', sa.Integer()),
        sa.Column('sys_saarc', sa.Integer()),
        sa.Column('remarks', sa.String(500), server_default='', nullable=False),
        sa.Column('verified_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id')),
        sa.Column('verified_at', sa.DateTime(timezone=True)),
        sa.Column('verified_sig', sa.String(400), server_default='', nullable=False),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('station_id', 'day', name='uq_caab_rec_row'),
    )
    op.create_index('ix_caab_rec_rows_month', 'caab_rec_rows', ['station_id', 'month'])


def downgrade() -> None:
    op.drop_index('ix_caab_rec_rows_month', 'caab_rec_rows')
    op.drop_table('caab_rec_rows')

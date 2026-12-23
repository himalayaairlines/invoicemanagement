"""Raise a discrepancy from an uploaded invoice: kept in the discrepancy record, with its disputes and e-mail

Revision ID: 0026
Revises: 0025
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('discrepancy_records', sa.Column('upload_id', postgresql.UUID(as_uuid=True),
                                                   sa.ForeignKey('summary_uploads.id', ondelete='SET NULL')))
    op.add_column('discrepancy_records', sa.Column('mail_text', sa.Text(), server_default=sa.text("''"), nullable=False))
    op.add_column('invoice_disputes', sa.Column('record_id', postgresql.UUID(as_uuid=True),
                                                sa.ForeignKey('discrepancy_records.id', ondelete='SET NULL')))


def downgrade() -> None:
    op.drop_column('invoice_disputes', 'record_id')
    op.drop_column('discrepancy_records', 'mail_text')
    op.drop_column('discrepancy_records', 'upload_id')

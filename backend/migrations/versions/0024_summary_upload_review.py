"""Invoice reconciliation: remarks and Verified on each uploaded invoice

Revision ID: 0024
Revises: 0023
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('summary_uploads', sa.Column('remarks', sa.Text(), server_default=sa.text("''"), nullable=False))
    op.add_column('summary_uploads', sa.Column('remarks_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id')))
    op.add_column('summary_uploads', sa.Column('remarks_at', sa.DateTime(timezone=True)))
    op.add_column('summary_uploads', sa.Column('verified_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id')))
    op.add_column('summary_uploads', sa.Column('verified_at', sa.DateTime(timezone=True)))


def downgrade() -> None:
    for c in ('verified_at', 'verified_by', 'remarks_at', 'remarks_by', 'remarks'):
        op.drop_column('summary_uploads', c)

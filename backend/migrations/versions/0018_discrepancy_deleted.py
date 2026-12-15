"""A discrepancy of the transit and tax check can be deleted (taken off the list; it can be put back)

Revision ID: 0018
Revises: 0017
"""
from alembic import op

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint('ck_discrepancy_status', 'discrepancy_reviews', type_='check')
    op.create_check_constraint('ck_discrepancy_status', 'discrepancy_reviews',
                               "status IN ('OPEN', 'INVESTIGATING', 'RESOLVED', 'ACCEPTED', 'DELETED')")


def downgrade() -> None:
    op.execute("UPDATE discrepancy_reviews SET status = 'ACCEPTED' WHERE status = 'DELETED'")
    op.drop_constraint('ck_discrepancy_status', 'discrepancy_reviews', type_='check')
    op.create_check_constraint('ck_discrepancy_status', 'discrepancy_reviews',
                               "status IN ('OPEN', 'INVESTIGATING', 'RESOLVED', 'ACCEPTED')")

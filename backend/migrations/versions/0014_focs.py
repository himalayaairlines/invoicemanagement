"""FOCS: the flight dispatch day-to-day record and shift handover, one per day; the flight dispatcher role

Revision ID: 0014
Revises: 0013
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None

ROLES_OLD = "role IN ('STATION_AGENT', 'STATION_MANAGER', 'CONTRACT_TEAM', 'HQ_REVIEWER', 'APPROVER', 'FINANCE', 'ADMIN')"
ROLES_NEW = ("role IN ('STATION_AGENT', 'STATION_MANAGER', 'CONTRACT_TEAM', 'HQ_REVIEWER', 'APPROVER', 'FINANCE', 'ADMIN', "
             "'FLIGHT_DISPATCH')")


def upgrade() -> None:
    op.drop_constraint('ck_user_role', 'users', type_='check')
    op.create_check_constraint('ck_user_role', 'users', ROLES_NEW)
    op.create_table(
        'focs_days',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('day', sa.Date(), nullable=False, unique=True),
        sa.Column('data', postgresql.JSONB(), nullable=False),
        sa.Column('updated_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('focs_days')
    op.execute("UPDATE users SET role = 'HQ_REVIEWER', active = false WHERE role = 'FLIGHT_DISPATCH'")
    op.drop_constraint('ck_user_role', 'users', type_='check')
    op.create_check_constraint('ck_user_role', 'users', ROLES_OLD)

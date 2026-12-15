"""usernames and forced password change

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('username', sa.String(length=60), nullable=True))
    op.add_column('users', sa.Column('must_change_password', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.alter_column('users', 'email',
               existing_type=sa.VARCHAR(length=254),
               nullable=True)
    op.create_index('uq_user_username_ci', 'users', [sa.literal_column('lower(username)')], unique=True)
    op.create_check_constraint("ck_user_sign_in_name", "users", "email IS NOT NULL OR username IS NOT NULL")
    op.create_check_constraint("ck_user_username", "users", "username ~ '^[A-Za-z0-9._-]{3,60}$'")


def downgrade() -> None:
    # Fails by design if any user has no email (signs in by username only): restore a backup instead.
    op.drop_constraint("ck_user_username", "users", type_="check")
    op.drop_constraint("ck_user_sign_in_name", "users", type_="check")
    op.drop_index('uq_user_username_ci', table_name='users')
    op.alter_column('users', 'email',
               existing_type=sa.VARCHAR(length=254),
               nullable=False)
    op.drop_column('users', 'must_change_password')
    op.drop_column('users', 'username')

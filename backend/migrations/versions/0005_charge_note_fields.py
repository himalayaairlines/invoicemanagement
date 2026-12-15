"""flight fields from the ground handling charge note

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flight_logs', sa.Column('flight_type', sa.String(8), server_default=sa.text("'SCHEDULE'"), nullable=False))
    op.add_column('flight_logs', sa.Column('configuration', sa.String(10), server_default=sa.text("''"), nullable=False))
    op.add_column('flight_logs', sa.Column('mtow_kg', sa.Integer(), nullable=True))
    op.add_column('flight_logs', sa.Column('route_from', sa.String(4), server_default=sa.text("''"), nullable=False))
    op.add_column('flight_logs', sa.Column('route_to', sa.String(4), server_default=sa.text("''"), nullable=False))
    op.create_check_constraint('ck_flight_type', 'flight_logs', "flight_type IN ('SCHEDULE', 'CHARTER')")
    op.create_check_constraint('ck_flight_configuration', 'flight_logs', "configuration IN ('', 'PAX', 'CARGO', 'COMBI')")
    op.create_check_constraint('ck_flight_mtow', 'flight_logs', "mtow_kg IS NULL OR (mtow_kg > 0 AND mtow_kg <= 700000)")


def downgrade() -> None:
    for name in ('ck_flight_mtow', 'ck_flight_configuration', 'ck_flight_type'):
        op.drop_constraint(name, 'flight_logs', type_='check')
    for col in ('route_to', 'route_from', 'mtow_kg', 'configuration', 'flight_type'):
        op.drop_column('flight_logs', col)

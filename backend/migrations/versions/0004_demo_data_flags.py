"""demo data flags

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('service_types', sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('stations', sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('tolerances', sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('vendors', sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    # Workflow history and the audit log stay append-only, with one controlled exception: the
    # "Remove demo data" action sets afin.purge_demo for its own transaction only (SET LOCAL),
    # so it can delete the history of demo records. Nothing else sets it.
    op.execute("""
        CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND current_setting('afin.purge_demo', true) = 'on' THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
        END $$
    """)


def downgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
        END $$
    """)
    op.drop_column('vendors', 'is_demo')
    op.drop_column('tolerances', 'is_demo')
    op.drop_column('stations', 'is_demo')
    op.drop_column('service_types', 'is_demo')

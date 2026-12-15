"""rate sheet: contract team role, percentage and MTOW-band rates, tax per contract

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

ROLES_OLD = "role IN ('STATION_AGENT', 'STATION_MANAGER', 'HQ_REVIEWER', 'APPROVER', 'FINANCE', 'ADMIN')"
ROLES_NEW = "role IN ('STATION_AGENT', 'STATION_MANAGER', 'CONTRACT_TEAM', 'HQ_REVIEWER', 'APPROVER', 'FINANCE', 'ADMIN')"


def upgrade() -> None:
    op.drop_constraint('ck_user_role', 'users', type_='check')
    op.create_check_constraint('ck_user_role', 'users', ROLES_NEW)

    # How a rate is charged: per unit of the quantity used, or as a percentage of other charges on the flight.
    op.add_column('rate_versions', sa.Column('basis', sa.String(8), server_default=sa.text("'UNIT'"), nullable=False))
    op.add_column('rate_versions', sa.Column('percent', sa.Numeric(7, 3), nullable=True))
    op.add_column('rate_versions', sa.Column('percent_of', sa.String(300), server_default=sa.text("''"), nullable=False))
    # Optional MTOW band (kg) for rates that depend on aircraft weight.
    op.add_column('rate_versions', sa.Column('mtow_from_kg', sa.Integer(), nullable=True))
    op.add_column('rate_versions', sa.Column('mtow_to_kg', sa.Integer(), nullable=True))
    op.create_check_constraint('ck_rate_basis', 'rate_versions', "basis IN ('UNIT', 'PERCENT')")
    op.create_check_constraint('ck_rate_percent', 'rate_versions',
                               "(basis = 'UNIT' AND percent IS NULL) OR "
                               "(basis = 'PERCENT' AND percent IS NOT NULL AND percent BETWEEN -100 AND 1000 AND unit_rate = 0)")
    op.create_check_constraint('ck_rate_mtow', 'rate_versions',
                               "(mtow_from_kg IS NULL OR mtow_from_kg >= 0) AND (mtow_to_kg IS NULL OR mtow_to_kg > 0) AND "
                               "(mtow_from_kg IS NULL OR mtow_to_kg IS NULL OR mtow_to_kg >= mtow_from_kg)")
    # Approved rates of one contract and service may not overlap in time within the same MTOW band.
    op.execute("ALTER TABLE rate_versions DROP CONSTRAINT ex_rate_no_overlap")
    op.execute("""
        ALTER TABLE rate_versions ADD CONSTRAINT ex_rate_no_overlap EXCLUDE USING gist (
            contract_id WITH =, service_code WITH =,
            daterange(effective_from, COALESCE(effective_to, 'infinity'::date), '[]') WITH &&,
            int4range(COALESCE(mtow_from_kg, 0), COALESCE(mtow_to_kg, 2147483646), '[]') WITH &&
        ) WHERE (status = 'APPROVED')
    """)

    # Tax added on the total (for example VAT 13% in Nepal).
    op.add_column('contracts', sa.Column('tax_name', sa.String(20), server_default=sa.text("'VAT'"), nullable=False))
    op.add_column('contracts', sa.Column('tax_pct', sa.Numeric(5, 2), nullable=True))
    op.create_check_constraint('ck_contract_tax', 'contracts', "tax_pct IS NULL OR tax_pct BETWEEN 0 AND 100")

    # KTM station list (loaded earlier as drafts): its percentage lines and VAT, as on the charge note.
    op.execute("""
        UPDATE rate_versions r SET basis = 'PERCENT', unit_rate = 0,
               percent = CASE r.service_code WHEN 'NAC_SLACK_HOUR' THEN -5 WHEN 'NAC_PEAK_SCHEDULE' THEN 5 ELSE 25 END,
               percent_of = CASE WHEN r.service_code = 'NAC_BEYOND_3H' THEN '' ELSE 'NAC_GH_MTOW,NAC_EXTRA_SEAT' END
          FROM contracts c
         WHERE r.contract_id = c.id AND c.reference = 'KTM-STATION' AND r.status = 'DRAFT'
           AND r.service_code IN ('NAC_SLACK_HOUR', 'NAC_PEAK_SCHEDULE', 'NAC_PEAK_CHARTER', 'NAC_BEYOND_3H')
    """)
    op.execute("UPDATE contracts SET tax_pct = 13 WHERE reference = 'KTM-STATION' AND tax_pct IS NULL")


def downgrade() -> None:
    op.drop_constraint('ck_contract_tax', 'contracts', type_='check')
    op.drop_column('contracts', 'tax_pct')
    op.drop_column('contracts', 'tax_name')
    op.execute("ALTER TABLE rate_versions DROP CONSTRAINT ex_rate_no_overlap")
    op.execute("""
        ALTER TABLE rate_versions ADD CONSTRAINT ex_rate_no_overlap EXCLUDE USING gist (
            contract_id WITH =, service_code WITH =,
            daterange(effective_from, COALESCE(effective_to, 'infinity'::date), '[]') WITH &&
        ) WHERE (status = 'APPROVED')
    """)
    for name in ('ck_rate_mtow', 'ck_rate_percent', 'ck_rate_basis'):
        op.drop_constraint(name, 'rate_versions', type_='check')
    for col in ('mtow_to_kg', 'mtow_from_kg', 'percent_of', 'percent', 'basis'):
        op.drop_column('rate_versions', col)
    op.execute("UPDATE users SET role = 'ADMIN' WHERE role = 'CONTRACT_TEAM'")
    op.drop_constraint('ck_user_role', 'users', type_='check')
    op.create_check_constraint('ck_user_role', 'users', ROLES_OLD)

"""agreement terms and sector manager verification

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('contracts', sa.Column('payment_terms_days', sa.Integer(), nullable=True))
    op.add_column('contracts', sa.Column('escalation_min_pct', sa.Numeric(precision=5, scale=2), nullable=True))
    op.add_column('contracts', sa.Column('notes', sa.String(length=600), server_default=sa.text("''"), nullable=False))
    op.add_column('flight_logs', sa.Column('verified_by', sa.UUID(), nullable=True))
    op.add_column('flight_logs', sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key('flight_logs_verified_by_fkey', 'flight_logs', 'users', ['verified_by'], ['id'])
    op.add_column('flight_services', sa.Column('not_used', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('flight_services', sa.Column('note', sa.String(length=200), server_default=sa.text("''"), nullable=False))
    op.alter_column('flight_services', 'service_code',
               existing_type=sa.VARCHAR(length=12),
               type_=sa.String(length=24),
               existing_nullable=False)
    op.alter_column('invoice_lines', 'service_code',
               existing_type=sa.VARCHAR(length=12),
               type_=sa.String(length=24),
               existing_nullable=False)
    op.add_column('invoice_lines', sa.Column('billable_quantity', sa.Numeric(precision=12, scale=3), nullable=True))
    op.add_column('invoices', sa.Column('invoice_date', sa.Date(), server_default=sa.text('CURRENT_DATE'), nullable=False))
    op.add_column('rate_versions', sa.Column('min_quantity', sa.Numeric(precision=12, scale=3), nullable=True))
    op.add_column('rate_versions', sa.Column('round_up', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('rate_versions', sa.Column('on_quotation', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.alter_column('rate_versions', 'service_code',
               existing_type=sa.VARCHAR(length=12),
               type_=sa.String(length=24),
               existing_nullable=False)
    op.add_column('service_types', sa.Column('sgha_section', sa.String(length=30), server_default=sa.text("''"), nullable=False))
    op.add_column('service_types', sa.Column('category', sa.String(length=40), server_default=sa.text("'General'"), nullable=False))
    op.add_column('service_types', sa.Column('common', sa.Boolean(), server_default=sa.text('true'), nullable=False))
    op.add_column('service_types', sa.Column('aircraft_types', sa.String(length=60), nullable=True))
    op.alter_column('service_types', 'code',
               existing_type=sa.VARCHAR(length=12),
               type_=sa.String(length=24),
               existing_nullable=False)
    op.alter_column('service_types', 'name',
               existing_type=sa.VARCHAR(length=80),
               type_=sa.String(length=120),
               existing_nullable=False)
    op.alter_column('service_types', 'unit',
               existing_type=sa.VARCHAR(length=20),
               type_=sa.String(length=60),
               existing_nullable=False)
    # --- check constraints (not detected by autogenerate) ---
    def recheck(table, name, expr):
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, expr)

    recheck("users", "ck_user_role",
            "role IN ('STATION_AGENT', 'STATION_MANAGER', 'HQ_REVIEWER', 'APPROVER', 'FINANCE', 'ADMIN')")
    recheck("flight_logs", "ck_flight_status", "status IN ('DRAFT', 'SUBMITTED', 'VERIFIED', 'RETURNED')")
    recheck("flight_logs", "ck_flight_submitted_complete",
            "status NOT IN ('SUBMITTED', 'VERIFIED') OR (scheduled_at IS NOT NULL AND actual_at IS NOT NULL AND submitted_at IS NOT NULL)")
    op.create_check_constraint("ck_flight_verified_by", "flight_logs",
                               "status <> 'VERIFIED' OR (verified_by IS NOT NULL AND verified_at IS NOT NULL)")
    recheck("flight_services", "ck_flight_service_qty", "quantity >= 0 AND (not_used OR quantity > 0)")
    op.create_check_constraint("ck_contract_terms", "contracts",
                               "payment_terms_days IS NULL OR payment_terms_days BETWEEN 0 AND 365")
    op.create_check_constraint("ck_rate_min_quantity", "rate_versions", "min_quantity IS NULL OR min_quantity > 0")
    # "Flight not submitted" becomes "not verified by the sector manager". Records that were only
    # submitted before this release now wait for the sector manager's verification.
    op.drop_constraint("ck_exception_kind", "invoice_exceptions", type_="check")
    op.execute("UPDATE invoice_exceptions SET kind = 'NOT_VERIFIED' WHERE kind = 'FLIGHT_NOT_SUBMITTED'")
    op.create_check_constraint(
        "ck_exception_kind", "invoice_exceptions",
        "kind IN ('NO_FLIGHT_RECORD', 'NOT_VERIFIED', 'SERVICE_NOT_USED', 'NO_APPROVED_RATE', 'QUOTATION_REQUIRED', "
        "'QUANTITY_MISMATCH', 'AMOUNT_VARIANCE', 'DUPLICATE_BILLING')")
    # Existing invoices: the invoice date was not recorded before; use the received date.
    op.execute("UPDATE invoices SET invoice_date = received_at::date")


def downgrade() -> None:
    # Reverses the schema only. It fails by design if data already uses the new states
    # (VERIFIED records, sector managers, not-used services, long service codes): restore a backup instead.
    def recheck(table, name, expr):
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, expr)

    op.drop_constraint("ck_exception_kind", "invoice_exceptions", type_="check")
    op.execute("UPDATE invoice_exceptions SET kind = 'FLIGHT_NOT_SUBMITTED' WHERE kind = 'NOT_VERIFIED'")
    op.create_check_constraint(
        "ck_exception_kind", "invoice_exceptions",
        "kind IN ('NO_FLIGHT_RECORD', 'FLIGHT_NOT_SUBMITTED', 'NO_APPROVED_RATE', 'QUANTITY_MISMATCH', "
        "'AMOUNT_VARIANCE', 'DUPLICATE_BILLING')")
    op.drop_constraint("ck_rate_min_quantity", "rate_versions", type_="check")
    op.drop_constraint("ck_contract_terms", "contracts", type_="check")
    recheck("flight_services", "ck_flight_service_qty", "quantity > 0")
    op.drop_constraint("ck_flight_verified_by", "flight_logs", type_="check")
    recheck("flight_logs", "ck_flight_submitted_complete",
            "status <> 'SUBMITTED' OR (scheduled_at IS NOT NULL AND actual_at IS NOT NULL AND submitted_at IS NOT NULL)")
    recheck("flight_logs", "ck_flight_status", "status IN ('DRAFT', 'SUBMITTED', 'RETURNED')")
    recheck("users", "ck_user_role", "role IN ('STATION_AGENT', 'HQ_REVIEWER', 'APPROVER', 'FINANCE', 'ADMIN')")
    op.alter_column('service_types', 'unit',
               existing_type=sa.String(length=60),
               type_=sa.VARCHAR(length=20),
               existing_nullable=False)
    op.alter_column('service_types', 'name',
               existing_type=sa.String(length=120),
               type_=sa.VARCHAR(length=80),
               existing_nullable=False)
    op.alter_column('service_types', 'code',
               existing_type=sa.String(length=24),
               type_=sa.VARCHAR(length=12),
               existing_nullable=False)
    op.drop_column('service_types', 'aircraft_types')
    op.drop_column('service_types', 'common')
    op.drop_column('service_types', 'category')
    op.drop_column('service_types', 'sgha_section')
    op.alter_column('rate_versions', 'service_code',
               existing_type=sa.String(length=24),
               type_=sa.VARCHAR(length=12),
               existing_nullable=False)
    op.drop_column('rate_versions', 'on_quotation')
    op.drop_column('rate_versions', 'round_up')
    op.drop_column('rate_versions', 'min_quantity')
    op.drop_column('invoices', 'invoice_date')
    op.drop_column('invoice_lines', 'billable_quantity')
    op.alter_column('invoice_lines', 'service_code',
               existing_type=sa.String(length=24),
               type_=sa.VARCHAR(length=12),
               existing_nullable=False)
    op.alter_column('flight_services', 'service_code',
               existing_type=sa.String(length=24),
               type_=sa.VARCHAR(length=12),
               existing_nullable=False)
    op.drop_column('flight_services', 'note')
    op.drop_column('flight_services', 'not_used')
    # WARNING: constraint name is None; this directive will fail as
    # rendered.  Add a name, or use a naming convention; see
    # https://alembic.sqlalchemy.org/en/latest/naming.html
    op.drop_constraint('flight_logs_verified_by_fkey', 'flight_logs', type_='foreignkey')
    op.drop_column('flight_logs', 'verified_at')
    op.drop_column('flight_logs', 'verified_by')
    op.drop_column('contracts', 'notes')
    op.drop_column('contracts', 'escalation_min_pct')
    op.drop_column('contracts', 'payment_terms_days')

"""initial schema

Revision ID: 0001
Revises: 
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('job_runs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('task_name', sa.String(length=60), nullable=False),
    sa.Column('args', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=10), server_default=sa.text("'QUEUED'"), nullable=False),
    sa.Column('attempts', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')", name='ck_job_status'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_job_status', 'job_runs', ['status', 'created_at'], unique=False)
    op.create_table('service_types',
    sa.Column('code', sa.String(length=12), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('unit', sa.String(length=20), nullable=False),
    sa.Column('sort_order', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.PrimaryKeyConstraint('code')
    )
    op.create_table('stations',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('code', sa.String(length=4), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('timezone', sa.String(length=64), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.CheckConstraint('code = upper(code) AND length(code) BETWEEN 3 AND 4', name='ck_station_code'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code')
    )
    op.create_table('tolerances',
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('absolute', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.CheckConstraint('absolute >= 0', name='ck_tolerance_nonneg'),
    sa.PrimaryKeyConstraint('currency')
    )
    op.create_table('users',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('full_name', sa.String(length=120), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=True),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('all_stations', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('is_demo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('failed_logins', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("role IN ('STATION_AGENT', 'HQ_REVIEWER', 'APPROVER', 'FINANCE', 'ADMIN')", name='ck_user_role'),
    sa.CheckConstraint('email = lower(email)', name='ck_user_email_lower'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('email')
    )
    op.create_table('vendors',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('code', sa.String(length=12), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code')
    )
    op.create_table('approval_permissions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('approve_limit', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('can_handoff', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name='ck_permission_currency'),
    sa.CheckConstraint('approve_limit IS NULL OR approve_limit > 0', name='ck_permission_limit'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'currency', name='uq_permission_user_currency')
    )
    op.create_table('audit_log',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('actor_id', sa.UUID(), nullable=True),
    sa.Column('actor_email', sa.String(length=254), nullable=False),
    sa.Column('action', sa.String(length=60), nullable=False),
    sa.Column('entity_type', sa.String(length=40), nullable=False),
    sa.Column('entity_id', sa.String(length=60), nullable=False),
    sa.Column('station_id', sa.UUID(), nullable=True),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('request_id', sa.String(length=40), nullable=True),
    sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_audit_at', 'audit_log', ['at'], unique=False)
    op.create_index('ix_audit_entity', 'audit_log', ['entity_type', 'entity_id'], unique=False)
    op.create_table('contracts',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('vendor_id', sa.UUID(), nullable=False),
    sa.Column('station_id', sa.UUID(), nullable=False),
    sa.Column('reference', sa.String(length=40), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('valid_from', sa.Date(), nullable=False),
    sa.Column('valid_to', sa.Date(), nullable=True),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name='ck_contract_currency'),
    sa.CheckConstraint('valid_to IS NULL OR valid_to >= valid_from', name='ck_contract_dates'),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendors.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('reference')
    )
    op.create_table('documents',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('storage_key', sa.String(length=200), nullable=False),
    sa.Column('filename', sa.String(length=200), nullable=False),
    sa.Column('content_type', sa.String(length=100), nullable=False),
    sa.Column('size_bytes', sa.BigInteger(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('station_id', sa.UUID(), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('uploaded_by', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('INVOICE_PDF', 'FINANCE_EXPORT')", name='ck_document_kind'),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('storage_key')
    )
    op.create_table('flight_logs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('station_id', sa.UUID(), nullable=False),
    sa.Column('operating_date', sa.Date(), nullable=False),
    sa.Column('flight_number', sa.String(length=8), nullable=False),
    sa.Column('movement', sa.String(length=3), nullable=False),
    sa.Column('aircraft_reg', sa.String(length=10), server_default=sa.text("''"), nullable=False),
    sa.Column('aircraft_type', sa.String(length=8), server_default=sa.text("''"), nullable=False),
    sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('actual_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('pax_adult', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('pax_child', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('pax_infant', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('remarks', sa.String(length=300), server_default=sa.text("''"), nullable=False),
    sa.Column('status', sa.String(length=10), server_default=sa.text("'DRAFT'"), nullable=False),
    sa.Column('return_reason', sa.String(length=500), nullable=True),
    sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.Column('submitted_by', sa.UUID(), nullable=True),
    sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("flight_number ~ '^[A-Z0-9]{2}[0-9]{1,4}[A-Z]?$'", name='ck_flight_number'),
    sa.CheckConstraint("movement IN ('ARR', 'DEP')", name='ck_flight_movement'),
    sa.CheckConstraint("status <> 'RETURNED' OR return_reason IS NOT NULL", name='ck_flight_return_reason'),
    sa.CheckConstraint("status <> 'SUBMITTED' OR (scheduled_at IS NOT NULL AND actual_at IS NOT NULL AND submitted_at IS NOT NULL)", name='ck_flight_submitted_complete'),
    sa.CheckConstraint("status IN ('DRAFT', 'SUBMITTED', 'RETURNED')", name='ck_flight_status'),
    sa.CheckConstraint('pax_adult >= 0 AND pax_child >= 0 AND pax_infant >= 0', name='ck_flight_pax'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.ForeignKeyConstraint(['submitted_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('station_id', 'operating_date', 'flight_number', 'movement', name='uq_flight_natural_key')
    )
    op.create_index('ix_flight_station_date', 'flight_logs', ['station_id', 'operating_date'], unique=False)
    op.create_table('import_batches',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('station_id', sa.UUID(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=80), nullable=False),
    sa.Column('row_count', sa.Integer(), nullable=False),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('station_id', 'idempotency_key', name='uq_import_key')
    )
    op.create_table('user_stations',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('station_id', sa.UUID(), nullable=False),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', 'station_id')
    )
    op.create_table('finance_exports',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('reference', sa.String(length=30), nullable=False),
    sa.Column('idempotency_key', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=10), server_default=sa.text("'PENDING'"), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=True),
    sa.Column('created_by', sa.UUID(), nullable=False),
    sa.Column('created_by_name', sa.String(length=120), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status <> 'READY' OR document_id IS NOT NULL", name='ck_export_ready_doc'),
    sa.CheckConstraint("status IN ('PENDING', 'READY', 'FAILED')", name='ck_export_status'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('idempotency_key'),
    sa.UniqueConstraint('reference')
    )
    op.create_table('flight_services',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('flight_log_id', sa.UUID(), nullable=False),
    sa.Column('service_code', sa.String(length=12), nullable=False),
    sa.Column('vendor_id', sa.UUID(), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.CheckConstraint('quantity > 0', name='ck_flight_service_qty'),
    sa.ForeignKeyConstraint(['flight_log_id'], ['flight_logs.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['service_code'], ['service_types.code'], ),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendors.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('flight_log_id', 'service_code', 'vendor_id', name='uq_flight_service')
    )
    op.create_table('invoices',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('vendor_id', sa.UUID(), nullable=False),
    sa.Column('station_id', sa.UUID(), nullable=False),
    sa.Column('invoice_number', sa.String(length=40), nullable=False),
    sa.Column('period_start', sa.Date(), nullable=False),
    sa.Column('period_end', sa.Date(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('billed_total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('expected_total', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('approved_total', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('open_exceptions', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.Column('status', sa.String(length=12), server_default=sa.text("'RECEIVED'"), nullable=False),
    sa.Column('return_reason', sa.String(length=500), nullable=True),
    sa.Column('assigned_to', sa.UUID(), nullable=True),
    sa.Column('document_id', sa.UUID(), nullable=True),
    sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('submitted_by', sa.UUID(), nullable=True),
    sa.Column('verified_by', sa.UUID(), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('approved_by', sa.UUID(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('version', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name='ck_invoice_currency'),
    sa.CheckConstraint("status <> 'RETURNED' OR return_reason IS NOT NULL", name='ck_invoice_return_reason'),
    sa.CheckConstraint("status IN ('RECEIVED', 'IN_REVIEW', 'RETURNED', 'VERIFIED', 'APPROVED', 'HANDED_OFF')", name='ck_invoice_status'),
    sa.CheckConstraint("status NOT IN ('APPROVED', 'HANDED_OFF') OR (approved_by IS NOT NULL AND approved_by <> verified_by)", name='ck_invoice_separation_of_duties'),
    sa.CheckConstraint("status NOT IN ('VERIFIED', 'APPROVED', 'HANDED_OFF') OR (open_exceptions = 0 AND approved_total IS NOT NULL AND verified_by IS NOT NULL)", name='ck_invoice_verified_clean'),
    sa.CheckConstraint('billed_total >= 0', name='ck_invoice_billed'),
    sa.CheckConstraint('period_end >= period_start', name='ck_invoice_period'),
    sa.ForeignKeyConstraint(['approved_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['assigned_to'], ['users.id'], ),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ),
    sa.ForeignKeyConstraint(['station_id'], ['stations.id'], ),
    sa.ForeignKeyConstraint(['submitted_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendors.id'], ),
    sa.ForeignKeyConstraint(['verified_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('vendor_id', 'invoice_number', name='uq_invoice_vendor_number')
    )
    op.create_index('ix_invoice_queue', 'invoices', ['status', 'station_id', 'received_at'], unique=False)
    op.create_table('rate_versions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('contract_id', sa.UUID(), nullable=False),
    sa.Column('service_code', sa.String(length=12), nullable=False),
    sa.Column('unit_rate', sa.Numeric(precision=14, scale=4), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('effective_to', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=12), server_default=sa.text("'DRAFT'"), nullable=False),
    sa.Column('source_note', sa.String(length=200), server_default=sa.text("''"), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.Column('approved_by', sa.UUID(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status = 'DRAFT' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)", name='ck_rate_approved_by'),
    sa.CheckConstraint("status IN ('DRAFT', 'APPROVED', 'RETIRED')", name='ck_rate_status'),
    sa.CheckConstraint('effective_to IS NULL OR effective_to >= effective_from', name='ck_rate_dates'),
    sa.CheckConstraint('unit_rate >= 0', name='ck_rate_nonneg'),
    sa.ForeignKeyConstraint(['approved_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['contract_id'], ['contracts.id'], ),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ),
    sa.ForeignKeyConstraint(['service_code'], ['service_types.code'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_rate_lookup', 'rate_versions', ['contract_id', 'service_code', 'effective_from'], unique=False)
    op.create_table('finance_export_items',
    sa.Column('export_id', sa.UUID(), nullable=False),
    sa.Column('invoice_id', sa.UUID(), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.ForeignKeyConstraint(['export_id'], ['finance_exports.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ),
    sa.PrimaryKeyConstraint('export_id', 'invoice_id'),
    sa.UniqueConstraint('invoice_id')
    )
    op.create_table('invoice_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('invoice_id', sa.UUID(), nullable=False),
    sa.Column('action', sa.String(length=24), nullable=False),
    sa.Column('actor_id', sa.UUID(), nullable=True),
    sa.Column('actor_name', sa.String(length=120), nullable=False),
    sa.Column('comment', sa.String(length=500), nullable=True),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=True),
    sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['actor_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_invoice_events_invoice_id'), 'invoice_events', ['invoice_id'], unique=False)
    op.create_table('invoice_lines',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('invoice_id', sa.UUID(), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('service_code', sa.String(length=12), nullable=False),
    sa.Column('service_date', sa.Date(), nullable=False),
    sa.Column('flight_number', sa.String(length=8), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=14, scale=4), nullable=False),
    sa.Column('billed_amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('matched_flight_log_id', sa.UUID(), nullable=True),
    sa.Column('logged_quantity', sa.Numeric(precision=12, scale=3), nullable=True),
    sa.Column('rate_version_id', sa.UUID(), nullable=True),
    sa.Column('expected_amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('variance', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('approved_amount', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.CheckConstraint('approved_amount IS NULL OR approved_amount >= 0', name='ck_line_approved'),
    sa.CheckConstraint('quantity > 0 AND unit_price >= 0 AND billed_amount >= 0', name='ck_line_amounts'),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['matched_flight_log_id'], ['flight_logs.id'], ),
    sa.ForeignKeyConstraint(['rate_version_id'], ['rate_versions.id'], ),
    sa.ForeignKeyConstraint(['service_code'], ['service_types.code'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('invoice_id', 'line_no', name='uq_invoice_line_no')
    )
    op.create_table('invoice_exceptions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('invoice_id', sa.UUID(), nullable=False),
    sa.Column('line_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('detail', sa.String(length=300), nullable=False),
    sa.Column('basis', sa.String(length=120), nullable=False),
    sa.Column('status', sa.String(length=10), server_default=sa.text("'OPEN'"), nullable=False),
    sa.Column('resolution', sa.String(length=24), nullable=True),
    sa.Column('resolution_note', sa.String(length=500), nullable=True),
    sa.Column('resolved_by', sa.UUID(), nullable=True),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("(status = 'OPEN' AND resolution IS NULL) OR (status = 'RESOLVED' AND resolution IS NOT NULL AND resolved_by IS NOT NULL AND resolved_at IS NOT NULL AND resolution_note IS NOT NULL)", name='ck_exception_resolution'),
    sa.CheckConstraint("kind IN ('NO_FLIGHT_RECORD', 'FLIGHT_NOT_SUBMITTED', 'NO_APPROVED_RATE', 'QUANTITY_MISMATCH', 'AMOUNT_VARIANCE', 'DUPLICATE_BILLING')", name='ck_exception_kind'),
    sa.CheckConstraint("resolution IS NULL OR resolution IN ('ACCEPT_EXPECTED', 'OVERRIDE_ACCEPT_BILLED', 'REJECT_LINE')", name='ck_exception_resolution_code'),
    sa.CheckConstraint("status IN ('OPEN', 'RESOLVED')", name='ck_exception_status'),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['line_id'], ['invoice_lines.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['resolved_by'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('line_id', 'kind', name='uq_exception_line_kind')
    )
    op.create_index(op.f('ix_invoice_exceptions_invoice_id'), 'invoice_exceptions', ['invoice_id'], unique=False)
    # --- rules the ORM metadata cannot express ---
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    # Approved rates for the same contract and service may never overlap in time.
    op.execute("""
        ALTER TABLE rate_versions ADD CONSTRAINT ex_rate_no_overlap EXCLUDE USING gist (
            contract_id WITH =, service_code WITH =,
            daterange(effective_from, COALESCE(effective_to, 'infinity'::date), '[]') WITH &&
        ) WHERE (status = 'APPROVED')
    """)
    op.execute("CREATE SEQUENCE finance_export_seq")
    # Workflow history and the audit log are append-only.
    op.execute("""
        CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'integrity_constraint_violation';
        END $$
    """)
    for table in ("audit_log", "invoice_events"):
        op.execute(f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION forbid_change()")
        op.execute(f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION forbid_change()")


def downgrade() -> None:
    for table in ("audit_log", "invoice_events"):
        op.execute(f"DROP TRIGGER {table}_append_only ON {table}")
        op.execute(f"DROP TRIGGER {table}_no_truncate ON {table}")
    op.execute("DROP FUNCTION forbid_change()")
    op.execute("DROP SEQUENCE finance_export_seq")
    op.execute("ALTER TABLE rate_versions DROP CONSTRAINT ex_rate_no_overlap")
    op.drop_index(op.f('ix_invoice_exceptions_invoice_id'), table_name='invoice_exceptions')
    op.drop_table('invoice_exceptions')
    op.drop_table('invoice_lines')
    op.drop_index(op.f('ix_invoice_events_invoice_id'), table_name='invoice_events')
    op.drop_table('invoice_events')
    op.drop_table('finance_export_items')
    op.drop_index('ix_rate_lookup', table_name='rate_versions')
    op.drop_table('rate_versions')
    op.drop_index('ix_invoice_queue', table_name='invoices')
    op.drop_table('invoices')
    op.drop_table('flight_services')
    op.drop_table('finance_exports')
    op.drop_table('user_stations')
    op.drop_table('import_batches')
    op.drop_index('ix_flight_station_date', table_name='flight_logs')
    op.drop_table('flight_logs')
    op.drop_table('documents')
    op.drop_table('contracts')
    op.drop_index('ix_audit_entity', table_name='audit_log')
    op.drop_index('ix_audit_at', table_name='audit_log')
    op.drop_table('audit_log')
    op.drop_table('approval_permissions')
    op.drop_table('vendors')
    op.drop_table('users')
    op.drop_table('tolerances')
    op.drop_table('stations')
    op.drop_table('service_types')
    op.drop_index('ix_job_status', table_name='job_runs')
    op.drop_table('job_runs')

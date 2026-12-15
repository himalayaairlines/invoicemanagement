"""flight log redesign: departure and arrival dates, cargo in and out, VIP flights, one-leg load and ATB,
"verified by" name, amount override per service, handling-charge adjustments, station time recording,
aircraft list

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None

CONDITIONS = "('ALWAYS', 'CHARTER', 'VIP', 'ONE_LEG', 'ATB_NO_LOAD', 'ATB_LOAD')"


def upgrade() -> None:
    # Flights: both dates of the segment; the station's own date stays in operating_date.
    op.add_column('flight_logs', sa.Column('departure_date', sa.Date(), nullable=True))
    op.add_column('flight_logs', sa.Column('arrival_date', sa.Date(), nullable=True))
    op.execute("UPDATE flight_logs SET departure_date = operating_date WHERE movement = 'DEP'")
    op.execute("UPDATE flight_logs SET arrival_date = operating_date WHERE movement = 'ARR'")
    # Cargo in and out replace the single cargo weight (kept as cargo in).
    op.add_column('flight_logs', sa.Column('cargo_in_kg', sa.Numeric(10, 1), nullable=True))
    op.add_column('flight_logs', sa.Column('cargo_out_kg', sa.Numeric(10, 1), nullable=True))
    op.execute("UPDATE flight_logs SET cargo_in_kg = cargo_kg")
    op.drop_constraint('ck_flight_cargo', 'flight_logs', type_='check')
    op.drop_column('flight_logs', 'cargo_kg')
    op.create_check_constraint('ck_flight_cargo', 'flight_logs',
                               "(cargo_in_kg IS NULL OR cargo_in_kg BETWEEN 0 AND 999999) AND "
                               "(cargo_out_kg IS NULL OR cargo_out_kg BETWEEN 0 AND 999999)")
    # Type of flight: schedule, charter or VIP
    op.drop_constraint('ck_flight_type', 'flight_logs', type_='check')
    op.create_check_constraint('ck_flight_type', 'flight_logs', "flight_type IN ('SCHEDULE', 'CHARTER', 'VIP')")
    op.add_column('flight_logs', sa.Column('one_leg_load', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('flight_logs', sa.Column('atb', sa.String(8), server_default=sa.text("''"), nullable=False))
    op.create_check_constraint('ck_flight_atb', 'flight_logs', "atb IN ('', 'NO_LOAD', 'LOAD')")
    # The station types the name of the person who verified; no separate sign-in is needed.
    op.add_column('flight_logs', sa.Column('verified_by_name', sa.String(80), server_default=sa.text("''"), nullable=False))
    op.drop_constraint('ck_flight_submitted_complete', 'flight_logs', type_='check')
    op.drop_constraint('ck_flight_verified_by', 'flight_logs', type_='check')
    op.create_check_constraint('ck_flight_verified_by', 'flight_logs',
                               "status <> 'VERIFIED' OR (verified_at IS NOT NULL AND (verified_by IS NOT NULL OR verified_by_name <> ''))")

    op.add_column('flight_services', sa.Column('amount_override', sa.Numeric(14, 2), nullable=True))
    op.create_check_constraint('ck_flight_service_amount', 'flight_services',
                               "amount_override IS NULL OR amount_override >= 0")

    op.add_column('service_types', sa.Column('adjustable', sa.Boolean(), server_default=sa.text('false'), nullable=False))

    op.add_column('stations', sa.Column('record_times', sa.Boolean(), server_default=sa.text('true'), nullable=False))

    op.create_table(
        'rate_adjustments',
        sa.Column('id', UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('contract_id', UUID(as_uuid=True), sa.ForeignKey('contracts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('code', sa.String(20), nullable=False),
        sa.Column('label', sa.String(120), nullable=False),
        sa.Column('percent', sa.Numeric(7, 3), nullable=False),
        sa.Column('condition', sa.String(12), nullable=False),
        sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('source_note', sa.String(200), server_default=sa.text("''"), nullable=False),
        sa.UniqueConstraint('contract_id', 'code', name='uq_rate_adjustment'),
        sa.CheckConstraint(f"condition IN {CONDITIONS}", name='ck_rate_adjustment_condition'),
        sa.CheckConstraint("percent BETWEEN -100 AND 1000", name='ck_rate_adjustment_percent'),
    )

    op.create_table(
        'aircraft',
        sa.Column('registration', sa.String(10), primary_key=True),
        sa.Column('aircraft_type', sa.String(8), nullable=False),
        sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.CheckConstraint("registration = upper(registration)", name='ck_aircraft_reg'),
    )
    op.execute("INSERT INTO aircraft (registration, aircraft_type) VALUES "
               "('9N-AJK', 'A319'), ('9N-ALM', 'A320'), ('9N-ALV', 'A320'), ('9N-ALW', 'A320')")


def downgrade() -> None:
    op.drop_table('aircraft')
    op.drop_table('rate_adjustments')
    op.drop_column('stations', 'record_times')
    op.drop_column('service_types', 'adjustable')
    op.drop_constraint('ck_flight_service_amount', 'flight_services', type_='check')
    op.drop_column('flight_services', 'amount_override')
    op.drop_constraint('ck_flight_verified_by', 'flight_logs', type_='check')
    op.execute("UPDATE flight_logs SET status = 'DRAFT' WHERE status = 'VERIFIED' AND verified_by IS NULL")
    op.create_check_constraint('ck_flight_verified_by', 'flight_logs',
                               "status <> 'VERIFIED' OR (verified_by IS NOT NULL AND verified_at IS NOT NULL)")
    op.drop_column('flight_logs', 'verified_by_name')
    op.drop_constraint('ck_flight_atb', 'flight_logs', type_='check')
    op.drop_column('flight_logs', 'atb')
    op.drop_column('flight_logs', 'one_leg_load')
    op.drop_constraint('ck_flight_type', 'flight_logs', type_='check')
    op.execute("UPDATE flight_logs SET flight_type = 'CHARTER' WHERE flight_type = 'VIP'")
    op.create_check_constraint('ck_flight_type', 'flight_logs', "flight_type IN ('SCHEDULE', 'CHARTER')")
    op.add_column('flight_logs', sa.Column('cargo_kg', sa.Numeric(10, 1), nullable=True))
    op.execute("UPDATE flight_logs SET cargo_kg = COALESCE(cargo_in_kg, 0) + COALESCE(cargo_out_kg, 0) "
               "WHERE cargo_in_kg IS NOT NULL OR cargo_out_kg IS NOT NULL")
    op.drop_constraint('ck_flight_cargo', 'flight_logs', type_='check')
    op.drop_column('flight_logs', 'cargo_out_kg')
    op.drop_column('flight_logs', 'cargo_in_kg')
    op.create_check_constraint('ck_flight_cargo', 'flight_logs', "cargo_kg IS NULL OR cargo_kg BETWEEN 0 AND 999999")
    op.drop_column('flight_logs', 'arrival_date')
    op.drop_column('flight_logs', 'departure_date')

"""Database model. Status values are VARCHAR + CHECK so new states are a plain migration."""
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric,
    String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

MONEY = Numeric(14, 2)
QTY = Numeric(12, 3)
RATE = Numeric(14, 4)

ROLES = ("STATION_AGENT", "STATION_MANAGER", "CONTRACT_TEAM", "HQ_REVIEWER", "APPROVER", "FINANCE", "ADMIN", "FLIGHT_DISPATCH")
# DRAFT (station staff) -> SUBMITTED (awaiting sector manager) -> VERIFIED (manager confirmed the services used)
FLIGHT_STATUSES = ("DRAFT", "SUBMITTED", "VERIFIED", "RETURNED")
INVOICE_STATUSES = ("RECEIVED", "IN_REVIEW", "RETURNED", "VERIFIED", "APPROVED", "HANDED_OFF")
EXCEPTION_KINDS = (
    "NO_FLIGHT_RECORD", "NOT_VERIFIED", "SERVICE_NOT_USED", "NO_APPROVED_RATE", "QUOTATION_REQUIRED",
    "QUANTITY_MISMATCH", "AMOUNT_VARIANCE", "DUPLICATE_BILLING",
)
RESOLUTIONS = ("ACCEPT_EXPECTED", "OVERRIDE_ACCEPT_BILLED", "REJECT_LINE")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Station(Base):
    __tablename__ = "stations"
    id: Mapped[uuid.UUID] = _uuid()
    code: Mapped[str] = mapped_column(String(4), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Whether flights here are logged with scheduled and actual times (not at KTM).
    record_times: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    __table_args__ = (CheckConstraint("code = upper(code) AND length(code) BETWEEN 3 AND 4", name="ck_station_code"),)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _uuid()
    # A person signs in with their username or their email; at least one of the two is set.
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    username: Mapped[str | None] = mapped_column(String(60))
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    # Set for a password an administrator gave out: the person must choose their own before doing anything.
    must_change_password: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    role: Mapped[str] = mapped_column(String(20))
    all_stations: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    failed_logins: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()
    stations: Mapped[list[Station]] = relationship(secondary="user_stations", lazy="selectin")
    permissions: Mapped[list["ApprovalPermission"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    __table_args__ = (
        CheckConstraint(_in("role", ROLES), name="ck_user_role"),
        CheckConstraint("email = lower(email)", name="ck_user_email_lower"),
        CheckConstraint("email IS NOT NULL OR username IS NOT NULL", name="ck_user_sign_in_name"),
        CheckConstraint("username ~ '^[A-Za-z0-9._-]{3,60}$'", name="ck_user_username"),
        Index("uq_user_username_ci", func.lower(username), unique=True),
    )


class UserStation(Base):
    __tablename__ = "user_stations"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"), primary_key=True)


class ApprovalPermission(Base):
    """Approval authority per currency. approve_limit NULL means the user cannot approve."""
    __tablename__ = "approval_permissions"
    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    currency: Mapped[str] = mapped_column(String(3))
    approve_limit: Mapped[Decimal | None] = mapped_column(MONEY)
    can_handoff: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    __table_args__ = (
        UniqueConstraint("user_id", "currency", name="uq_permission_user_currency"),
        CheckConstraint("approve_limit IS NULL OR approve_limit > 0", name="ck_permission_limit"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_permission_currency"),
    )


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[uuid.UUID] = _uuid()
    code: Mapped[str] = mapped_column(String(12), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class ServiceType(Base):
    __tablename__ = "service_types"
    """Catalogue of chargeable services. Which of them a station can use comes from its contracts' rates."""
    code: Mapped[str] = mapped_column(String(24), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    unit: Mapped[str] = mapped_column(String(60))
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    sgha_section: Mapped[str] = mapped_column(String(30), server_default=text("''"))  # clause in the handling agreement
    category: Mapped[str] = mapped_column(String(40), server_default=text("'General'"))
    # Shown as a column in the station grid; other services are entered in the flight's service sheet.
    common: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # Comma-separated aircraft types the service applies to (NULL = any), e.g. "A319,A320".
    aircraft_types: Mapped[str | None] = mapped_column(String(60))
    # The contract's handling-charge adjustments (charter, VIP, one-leg load, ATB ...) apply to its rate.
    adjustable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Put on every new flight with quantity 0, so the station only fills in the quantities.
    preselected: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class Contract(Base):
    __tablename__ = "contracts"
    id: Mapped[uuid.UUID] = _uuid()
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vendors.id"))
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    reference: Mapped[str] = mapped_column(String(40), unique=True)
    currency: Mapped[str] = mapped_column(String(3))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    payment_terms_days: Mapped[int | None] = mapped_column(Integer)  # days from invoice date to due date
    escalation_min_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))  # minimum yearly increase, if agreed
    notes: Mapped[str] = mapped_column(String(600), server_default=text("''"))
    tax_name: Mapped[str] = mapped_column(String(20), server_default=text("'VAT'"))
    tax_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))  # added on the flight total, e.g. VAT 13%
    # Which invoice this contract's charges are checked against: '' (not set), AIRPORT or GROUND_HANDLING.
    invoice_kind: Mapped[str] = mapped_column(String(16), server_default=text("''"))
    # The agent's bank guarantee (or deposit) held under this agreement: until when, and a short note (amount, bank).
    guarantee_until: Mapped[date | None] = mapped_column(Date)
    guarantee_note: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    vendor: Mapped[Vendor] = relationship(lazy="selectin")
    station: Mapped[Station] = relationship(lazy="selectin")
    __table_args__ = (
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="ck_contract_dates"),
        CheckConstraint("payment_terms_days IS NULL OR payment_terms_days BETWEEN 0 AND 365", name="ck_contract_terms"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_contract_currency"),
        CheckConstraint("tax_pct IS NULL OR tax_pct BETWEEN 0 AND 100", name="ck_contract_tax"),
        CheckConstraint("invoice_kind IN ('', 'AIRPORT', 'GROUND_HANDLING')", name="ck_contract_invoice_kind"),
    )


class RateVersion(Base):
    """A dated unit rate. Only APPROVED versions are used; approved versions of the same
    contract and service may not overlap (exclusion constraint added in the migration)."""
    __tablename__ = "rate_versions"
    id: Mapped[uuid.UUID] = _uuid()
    contract_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contracts.id"))
    service_code: Mapped[str] = mapped_column(ForeignKey("service_types.code"))
    unit_rate: Mapped[Decimal] = mapped_column(RATE)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    # Charging rules from the agreement, applied to the quantity the sector manager confirmed.
    min_quantity: Mapped[Decimal | None] = mapped_column(QTY)  # e.g. "minimum one hour"
    round_up: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))  # "per hour or part thereof"
    # "To be informed": no fixed rate; each use needs the vendor's quotation checked by a reviewer.
    on_quotation: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # UNIT: unit_rate x chargeable quantity. PERCENT: percent of other charges on the same flight
    # (percent_of lists their service codes; empty means every charge worked out before this one).
    basis: Mapped[str] = mapped_column(String(8), server_default=text("'UNIT'"))
    percent: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))
    percent_of: Mapped[str] = mapped_column(String(300), server_default=text("''"))
    # Optional MTOW band in kg (inclusive) for weight-dependent charges such as basic handling.
    mtow_from_kg: Mapped[int | None] = mapped_column(Integer)
    mtow_to_kg: Mapped[int | None] = mapped_column(Integer)
    # Charged quantity taken from the flight instead of the recorded quantity:
    # POB_NEPALI, POB_FOREIGN, POB_TOTAL (passengers), CARGO_KG or MTOW_T (per 1,000 kg of MTOW or part); '' = as recorded.
    quantity_from: Mapped[str] = mapped_column(String(12), server_default=text("''"))
    status: Mapped[str] = mapped_column(String(12), server_default=text("'DRAFT'"))
    source_note: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()
    contract: Mapped[Contract] = relationship(lazy="selectin")
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT', 'APPROVED', 'RETIRED')", name="ck_rate_status"),
        CheckConstraint("unit_rate >= 0", name="ck_rate_nonneg"),
        CheckConstraint("basis IN ('UNIT', 'PERCENT')", name="ck_rate_basis"),
        CheckConstraint("quantity_from IN ('', 'POB_NEPALI', 'POB_FOREIGN', 'POB_TOTAL', 'CARGO_KG', 'MTOW_T')", name="ck_rate_quantity_from"),
        CheckConstraint("(basis = 'UNIT' AND percent IS NULL) OR "
                        "(basis = 'PERCENT' AND percent IS NOT NULL AND percent BETWEEN -100 AND 1000 AND unit_rate = 0)",
                        name="ck_rate_percent"),
        CheckConstraint("(mtow_from_kg IS NULL OR mtow_from_kg >= 0) AND (mtow_to_kg IS NULL OR mtow_to_kg > 0) AND "
                        "(mtow_from_kg IS NULL OR mtow_to_kg IS NULL OR mtow_to_kg >= mtow_from_kg)", name="ck_rate_mtow"),
        CheckConstraint("min_quantity IS NULL OR min_quantity > 0", name="ck_rate_min_quantity"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="ck_rate_dates"),
        CheckConstraint("status = 'DRAFT' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)", name="ck_rate_approved_by"),
        Index("ix_rate_lookup", "contract_id", "service_code", "effective_from"),
    )


ADJUSTMENT_CONDITIONS = ("ALWAYS", "CHARTER", "VIP", "ONE_LEG", "PROMO", "ATB_NO_LOAD", "ATB_LOAD")


class RateAdjustment(Base):
    """A percentage applied to a contract's adjustable rate (the handling charge): added together on the
    base rate for ALWAYS/CHARTER/VIP/ONE_LEG, then an ATB adds its percent of that adjusted rate."""
    __tablename__ = "rate_adjustments"
    id: Mapped[uuid.UUID] = _uuid()
    contract_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contracts.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(120))
    percent: Mapped[Decimal] = mapped_column(Numeric(7, 3))
    condition: Mapped[str] = mapped_column(String(12))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    sort_order: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    source_note: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    __table_args__ = (
        UniqueConstraint("contract_id", "code", name="uq_rate_adjustment"),
        CheckConstraint(_in("condition", ADJUSTMENT_CONDITIONS), name="ck_rate_adjustment_condition"),
        CheckConstraint("percent BETWEEN -100 AND 1000", name="ck_rate_adjustment_percent"),
    )


class Aircraft(Base):
    __tablename__ = "aircraft"
    registration: Mapped[str] = mapped_column(String(10), primary_key=True)
    aircraft_type: Mapped[str] = mapped_column(String(8))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    mtow_kg: Mapped[int | None] = mapped_column(Integer)   # used for weight-based charges when the flight has no MTOW typed
    __table_args__ = (CheckConstraint("registration = upper(registration)", name="ck_aircraft_reg"),
                      CheckConstraint("mtow_kg IS NULL OR (mtow_kg > 0 AND mtow_kg <= 700000)", name="ck_aircraft_mtow"))


class Tolerance(Base):
    """Variance tolerance per currency. Synthetic until the airline approves real values."""
    __tablename__ = "tolerances"
    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    absolute: Mapped[Decimal] = mapped_column(MONEY)
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    __table_args__ = (CheckConstraint("absolute >= 0", name="ck_tolerance_nonneg"),)


class FlightLog(Base):
    __tablename__ = "flight_logs"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    operating_date: Mapped[date] = mapped_column(Date)  # station-local date
    flight_number: Mapped[str] = mapped_column(String(8))
    movement: Mapped[str] = mapped_column(String(3))
    aircraft_reg: Mapped[str] = mapped_column(String(10), server_default=text("''"))
    aircraft_type: Mapped[str] = mapped_column(String(8), server_default=text("''"))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pax_adult: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    pax_child: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    pax_infant: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # Passengers by nationality (for Passenger Service Charge and Tourism Service Fee) and cargo weight
    pax_nepali: Mapped[int | None] = mapped_column(Integer)
    pax_foreign: Mapped[int | None] = mapped_column(Integer)
    pax_transit: Mapped[int | None] = mapped_column(Integer)            # transit (DT)
    pax_pob: Mapped[int | None] = mapped_column(Integer)                # total POB, as entered
    pax_saarc: Mapped[int | None] = mapped_column(Integer)              # Dhaka: SAARC passengers as typed (blank: worked out)
    # Transit passengers by onward sector, e.g. {"DXB": 12, "DMM": 3} on a Dhaka-Kathmandu flight (their taxes differ
    # from point-to-point passengers'); when given, pax_transit is their total.
    transit_sectors: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    cargo_in_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    cargo_out_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 1))
    departure_date: Mapped[date | None] = mapped_column(Date)
    arrival_date: Mapped[date | None] = mapped_column(Date)
    one_leg_load: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))   # completely empty one way
    promo_period: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))   # GBIA/PKR promotional period
    atb: Mapped[str] = mapped_column(String(8), server_default=text("''"))              # '', NO_LOAD or LOAD
    verified_by_name: Mapped[str] = mapped_column(String(80), server_default=text("''"))
    remarks: Mapped[str] = mapped_column(String(300), server_default=text("''"))
    # From the ground handling charge note
    flight_type: Mapped[str] = mapped_column(String(8), server_default=text("'SCHEDULE'"))   # SCHEDULE, CHARTER or VIP
    configuration: Mapped[str] = mapped_column(String(10), server_default=text("''"))        # PAX, CARGO or COMBI
    mtow_kg: Mapped[int | None] = mapped_column(Integer)
    route_from: Mapped[str] = mapped_column(String(4), server_default=text("''"))            # arrival from
    route_to: Mapped[str] = mapped_column(String(4), server_default=text("''"))              # departure to
    status: Mapped[str] = mapped_column(String(10), server_default=text("'DRAFT'"))
    return_reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))  # sector manager
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    station: Mapped[Station] = relationship(lazy="selectin")
    services: Mapped[list["FlightService"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", back_populates="flight_log", order_by="FlightService.service_code")
    __table_args__ = (
        UniqueConstraint("station_id", "operating_date", "flight_number", "movement", name="uq_flight_natural_key"),
        CheckConstraint(_in("status", FLIGHT_STATUSES), name="ck_flight_status"),
        CheckConstraint("movement IN ('ARR', 'DEP')", name="ck_flight_movement"),
        CheckConstraint("flight_type IN ('SCHEDULE', 'CHARTER', 'VIP')", name="ck_flight_type"),
        CheckConstraint("atb IN ('', 'NO_LOAD', 'LOAD')", name="ck_flight_atb"),
        CheckConstraint("pax_transit IS NULL OR pax_transit BETWEEN 0 AND 999", name="ck_flight_pax_transit"),
        CheckConstraint("pax_pob IS NULL OR pax_pob BETWEEN 0 AND 999", name="ck_flight_pax_pob"),
        CheckConstraint("configuration IN ('', 'PAX', 'CARGO', 'COMBI')", name="ck_flight_configuration"),
        CheckConstraint("mtow_kg IS NULL OR (mtow_kg > 0 AND mtow_kg <= 700000)", name="ck_flight_mtow"),
        CheckConstraint("flight_number ~ '^[A-Z0-9]{2}[0-9]{1,4}[A-Z]?$'", name="ck_flight_number"),
        CheckConstraint("pax_adult >= 0 AND pax_child >= 0 AND pax_infant >= 0", name="ck_flight_pax"),
        CheckConstraint("(pax_nepali IS NULL OR pax_nepali BETWEEN 0 AND 999) AND (pax_foreign IS NULL OR pax_foreign BETWEEN 0 AND 999)",
                        name="ck_flight_pob"),
        CheckConstraint("(cargo_in_kg IS NULL OR cargo_in_kg BETWEEN 0 AND 999999) AND "
                        "(cargo_out_kg IS NULL OR cargo_out_kg BETWEEN 0 AND 999999)", name="ck_flight_cargo"),
        CheckConstraint("status <> 'RETURNED' OR return_reason IS NOT NULL", name="ck_flight_return_reason"),
        CheckConstraint("status <> 'VERIFIED' OR (verified_at IS NOT NULL AND (verified_by IS NOT NULL OR verified_by_name <> ''))",
                        name="ck_flight_verified_by"),
        Index("ix_flight_station_date", "station_id", "operating_date"),
    )


class FlightService(Base):
    __tablename__ = "flight_services"
    id: Mapped[uuid.UUID] = _uuid()
    flight_log_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("flight_logs.id", ondelete="CASCADE"))
    service_code: Mapped[str] = mapped_column(ForeignKey("service_types.code"))
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vendors.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    # The sector manager's finding that the service was NOT provided. Kept (not deleted) so that a
    # vendor line billing it is flagged as "confirmed not used" instead of "no record".
    not_used: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    note: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    # Amount typed by the station instead of the one worked out from the rate (NULL = worked out).
    amount_override: Mapped[Decimal | None] = mapped_column(MONEY)
    flight_log: Mapped[FlightLog] = relationship(back_populates="services")
    __table_args__ = (
        UniqueConstraint("flight_log_id", "service_code", "vendor_id", name="uq_flight_service"),
        CheckConstraint("quantity >= 0 AND (not_used OR quantity > 0)", name="ck_flight_service_qty"),
        CheckConstraint("amount_override IS NULL OR amount_override >= 0", name="ck_flight_service_amount"),
    )


class ImportBatch(Base):
    """Records a committed import so a retried request with the same key is a no-op."""
    __tablename__ = "import_batches"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    idempotency_key: Mapped[str] = mapped_column(String(80))
    row_count: Mapped[int] = mapped_column(Integer)
    result: Mapped[dict] = mapped_column(JSONB)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()
    __table_args__ = (UniqueConstraint("station_id", "idempotency_key", name="uq_import_key"),)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = _uuid()
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    # NULL station = HQ-only document (for example a Finance export covering several stations).
    station_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stations.id"))
    kind: Mapped[str] = mapped_column(String(20))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()
    __table_args__ = (CheckConstraint("kind IN ('INVOICE_PDF', 'FINANCE_EXPORT')", name="ck_document_kind"),)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[uuid.UUID] = _uuid()
    vendor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("vendors.id"))
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    invoice_number: Mapped[str] = mapped_column(String(40))
    invoice_date: Mapped[date] = mapped_column(Date, server_default=func.current_date())
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3))
    billed_total: Mapped[Decimal] = mapped_column(MONEY)
    expected_total: Mapped[Decimal | None] = mapped_column(MONEY)
    approved_total: Mapped[Decimal | None] = mapped_column(MONEY)
    open_exceptions: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(12), server_default=text("'RECEIVED'"))
    return_reason: Mapped[str | None] = mapped_column(String(500))
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("documents.id"))
    received_at: Mapped[datetime] = _now()
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    vendor: Mapped[Vendor] = relationship(lazy="selectin")
    station: Mapped[Station] = relationship(lazy="selectin")
    assignee: Mapped[User | None] = relationship(foreign_keys=[assigned_to], lazy="selectin")
    lines: Mapped[list["InvoiceLine"]] = relationship(
        cascade="all, delete-orphan", back_populates="invoice", order_by="InvoiceLine.line_no")
    __table_args__ = (
        UniqueConstraint("vendor_id", "invoice_number", name="uq_invoice_vendor_number"),
        CheckConstraint(_in("status", INVOICE_STATUSES), name="ck_invoice_status"),
        CheckConstraint("period_end >= period_start", name="ck_invoice_period"),
        CheckConstraint("billed_total >= 0", name="ck_invoice_billed"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_invoice_currency"),
        CheckConstraint("status <> 'RETURNED' OR return_reason IS NOT NULL", name="ck_invoice_return_reason"),
        CheckConstraint(
            "status NOT IN ('VERIFIED', 'APPROVED', 'HANDED_OFF') OR "
            "(open_exceptions = 0 AND approved_total IS NOT NULL AND verified_by IS NOT NULL)",
            name="ck_invoice_verified_clean"),
        CheckConstraint(
            "status NOT IN ('APPROVED', 'HANDED_OFF') OR (approved_by IS NOT NULL AND approved_by <> verified_by)",
            name="ck_invoice_separation_of_duties"),
        Index("ix_invoice_queue", "status", "station_id", "received_at"),
    )


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"
    id: Mapped[uuid.UUID] = _uuid()
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    service_code: Mapped[str] = mapped_column(ForeignKey("service_types.code"))
    service_date: Mapped[date] = mapped_column(Date)
    flight_number: Mapped[str] = mapped_column(String(8))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    unit_price: Mapped[Decimal] = mapped_column(RATE)
    billed_amount: Mapped[Decimal] = mapped_column(MONEY)
    # Filled by the matching job
    matched_flight_log_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("flight_logs.id"))
    logged_quantity: Mapped[Decimal | None] = mapped_column(QTY)
    billable_quantity: Mapped[Decimal | None] = mapped_column(QTY)  # after minimum and round-up rules
    rate_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rate_versions.id"))
    expected_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    variance: Mapped[Decimal | None] = mapped_column(MONEY)
    approved_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    invoice: Mapped[Invoice] = relationship(back_populates="lines")
    exceptions: Mapped[list["InvoiceException"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="InvoiceException.kind")
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_no", name="uq_invoice_line_no"),
        CheckConstraint("quantity > 0 AND unit_price >= 0 AND billed_amount >= 0", name="ck_line_amounts"),
        CheckConstraint("approved_amount IS NULL OR approved_amount >= 0", name="ck_line_approved"),
    )


class InvoiceException(Base):
    __tablename__ = "invoice_exceptions"
    id: Mapped[uuid.UUID] = _uuid()
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    line_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoice_lines.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(24))
    detail: Mapped[str] = mapped_column(String(300))
    basis: Mapped[str] = mapped_column(String(120))  # figures the exception was raised on
    status: Mapped[str] = mapped_column(String(10), server_default=text("'OPEN'"))
    resolution: Mapped[str | None] = mapped_column(String(24))
    resolution_note: Mapped[str | None] = mapped_column(String(500))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("line_id", "kind", name="uq_exception_line_kind"),
        CheckConstraint(_in("kind", EXCEPTION_KINDS), name="ck_exception_kind"),
        CheckConstraint("status IN ('OPEN', 'RESOLVED')", name="ck_exception_status"),
        CheckConstraint(
            "(status = 'OPEN' AND resolution IS NULL) OR (status = 'RESOLVED' AND resolution IS NOT NULL "
            "AND resolved_by IS NOT NULL AND resolved_at IS NOT NULL AND resolution_note IS NOT NULL)",
            name="ck_exception_resolution"),
        CheckConstraint("resolution IS NULL OR " + _in("resolution", RESOLUTIONS), name="ck_exception_resolution_code"),
    )


class InvoiceEvent(Base):
    """Append-only workflow history (a trigger in the migration blocks UPDATE and DELETE)."""
    __tablename__ = "invoice_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id"), index=True)
    action: Mapped[str] = mapped_column(String(24))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_name: Mapped[str] = mapped_column(String(120))
    comment: Mapped[str | None] = mapped_column(String(500))
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    currency: Mapped[str | None] = mapped_column(String(3))
    at: Mapped[datetime] = _now()


class FinanceExport(Base):
    __tablename__ = "finance_exports"
    id: Mapped[uuid.UUID] = _uuid()
    reference: Mapped[str] = mapped_column(String(30), unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[str] = mapped_column(String(10), server_default=text("'PENDING'"))
    document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("documents.id"))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_by_name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = _now()
    items: Mapped[list["FinanceExportItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    __table_args__ = (
        CheckConstraint("status IN ('PENDING', 'READY', 'FAILED')", name="ck_export_status"),
        CheckConstraint("status <> 'READY' OR document_id IS NOT NULL", name="ck_export_ready_doc"),
    )


class FinanceExportItem(Base):
    __tablename__ = "finance_export_items"
    export_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("finance_exports.id", ondelete="CASCADE"), primary_key=True)
    # An invoice can be handed to Finance exactly once.
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id"), primary_key=True, unique=True)
    currency: Mapped[str] = mapped_column(String(3))
    amount: Mapped[Decimal] = mapped_column(MONEY)


class AuditLog(Base):
    """Append-only (trigger in the migration)."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _now()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    actor_email: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(60))
    station_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stations.id"))
    detail: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    request_id: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"), Index("ix_audit_at", "at"))


class JobRun(Base):
    """One row per background job. Written in the same transaction as the business change,
    so a job that never reached the broker is still visible and can be retried."""
    __tablename__ = "job_runs"
    id: Mapped[uuid.UUID] = _uuid()
    task_name: Mapped[str] = mapped_column(String(60))
    args: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(10), server_default=text("'QUEUED'"))
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        CheckConstraint("status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED')", name="ck_job_status"),
        Index("ix_job_status", "status", "created_at"),
    )


class FocsDay(Base):
    """FOCS: one day's flight dispatch record and shift handover (Appendix 29 of the Flight Dispatch Process Manual),
    held as the values a dispatcher types; everything the Excel works out with formulas is worked out from them."""
    __tablename__ = "focs_days"
    id: Mapped[uuid.UUID] = _uuid()
    day: Mapped[date] = mapped_column(Date, unique=True)
    data: Mapped[dict] = mapped_column(JSONB)
    updated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _now()
    created_at: Mapped[datetime] = _now()


class TransitImport(Base):
    """A month's H9 report imported to check a station's entries: TRANSIT (transit passengers by date and onward
    sector) or POB (passengers on board by date and flight)."""
    __tablename__ = "transit_imports"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    month: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(10))
    rows: Mapped[list] = mapped_column(JSONB)
    warnings: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    file_name: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = _now()
    __table_args__ = (UniqueConstraint("station_id", "month", "kind", name="uq_transit_import"),
                      CheckConstraint("kind IN ('TRANSIT', 'POB')", name="ck_transit_import_kind"))


class TaxInvoice(Base):
    """A month's airport tax invoice imported to check against the station's flights (Dhaka: CAAB). rows: one per
    tax code ({code, label, pax, amount, currency}), or per flight ({date, flight, code, pax, amount, currency})."""
    __tablename__ = "tax_invoices"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    month: Mapped[date] = mapped_column(Date)
    invoice_no: Mapped[str] = mapped_column(String(60), server_default=text("''"))
    rows: Mapped[list] = mapped_column(JSONB)
    warnings: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    file_name: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = _now()
    kind: Mapped[str] = mapped_column(String(8), server_default=text("'OTHER'"))   # P7P8, OW, FATT or OTHER
    details: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))  # the lines as read, correctable
    __table_args__ = (UniqueConstraint("station_id", "month", "kind", name="uq_tax_invoice"),)


class CaabRecRow(Base):
    """One date of the CAAB passenger reconciliation (Dhaka): the station's changes to the flight log's figures for the
    reconciliation only (None = as in the flight log), its remarks, and its verification. Every change is also in the
    audit log. verified_sig: the figures as they were when verified; if they change, the date is no longer verified."""
    __tablename__ = "caab_rec_rows"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    month: Mapped[date] = mapped_column(Date)
    day: Mapped[date] = mapped_column(Date)
    sys_pob: Mapped[int | None] = mapped_column(Integer)
    sys_non_saarc: Mapped[int | None] = mapped_column(Integer)
    sys_saarc: Mapped[int | None] = mapped_column(Integer)
    remarks: Mapped[str] = mapped_column(String(500), server_default=text("''"))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_sig: Mapped[str] = mapped_column(String(400), server_default=text("''"))
    # Figures entered by hand where H9's detail or CAAB's documents are not imported (or lack the date): used only then.
    h9_pob: Mapped[int | None] = mapped_column(Integer)
    h9_non_saarc: Mapped[int | None] = mapped_column(Integer)
    caab_total: Mapped[int | None] = mapped_column(Integer)
    caab_area1: Mapped[int | None] = mapped_column(Integer)
    caab_area2: Mapped[int | None] = mapped_column(Integer)
    billed_ow: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    billed_fatt: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    billed_bd: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    billed_p7p8: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    updated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _now()
    __table_args__ = (UniqueConstraint("station_id", "day", name="uq_caab_rec_row"),)


class DiscrepancyRecord(Base):
    """A discrepancy raised with an airport, handling agent or authority (the admin team's record): what was raised,
    the credit note expected, and what came of it."""
    __tablename__ = "discrepancy_records"
    id: Mapped[uuid.UUID] = _uuid()
    date_raised: Mapped[date] = mapped_column(Date)
    raised_to: Mapped[str] = mapped_column(String(80))
    station_code: Mapped[str] = mapped_column(String(3), server_default=text("''"))
    discrepancy: Mapped[str] = mapped_column(Text)
    action_taken: Mapped[str] = mapped_column(String(300), server_default=text("''"))
    status: Mapped[str] = mapped_column(String(12), server_default=text("'PENDING'"))       # PENDING or DONE
    outcome: Mapped[str] = mapped_column(String(20), server_default=text("'OPEN'"))
    currency: Mapped[str] = mapped_column(String(3), server_default=text("''"))
    expected_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    expected_text: Mapped[str] = mapped_column(String(120), server_default=text("''"))
    recovered_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    credit_note: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # Raised from an uploaded invoice: the invoice, and the e-mail sent to the agent
    upload_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("summary_uploads.id", ondelete="SET NULL"))
    mail_text: Mapped[str] = mapped_column(Text, server_default=text("''"))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _now()


class FxRate(Base):
    """How many of a currency make one US dollar, for the discrepancy dashboard's USD totals."""
    __tablename__ = "fx_rates"
    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    per_usd: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    source: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _now()


class SummaryUpload(Base):
    """A handling agent's invoice uploaded to the station summary (Dubai: dnata), read into its summary lines and its
    flights. It may cover a week, a fortnight or a month; the summary takes the flights in the dates chosen."""
    __tablename__ = "summary_uploads"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    kind: Mapped[str] = mapped_column(String(20))                    # the invoice: AIRPORT or GROUND_HANDLING
    invoice_no: Mapped[str] = mapped_column(String(60), server_default=text("''"))
    period_from: Mapped[date] = mapped_column(Date)
    period_to: Mapped[date] = mapped_column(Date)
    data: Mapped[dict] = mapped_column(JSONB)
    warnings: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    file_name: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = _now()
    # The verification staff's check of the invoice: their remarks (a discrepancy, waiting for an email, …) and Verified.
    remarks: Mapped[str] = mapped_column(Text, server_default=text("''"))
    remarks_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    remarks_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InvoiceDispute(Base):
    """A line of an uploaded invoice disputed with the agent, followed until it is credited, rejected or withdrawn."""
    __tablename__ = "invoice_disputes"
    id: Mapped[uuid.UUID] = _uuid()
    upload_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("summary_uploads.id", ondelete="CASCADE"), index=True)
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    invoice_no: Mapped[str] = mapped_column(String(60), server_default=text("''"))
    line: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3), server_default=text("''"))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))          # amount disputed
    reason: Mapped[str] = mapped_column(Text, server_default=text("''"))
    # OPEN (noted) -> RAISED (sent to the agent) -> ACCEPTED (credit expected) -> CREDITED; or REJECTED / WITHDRAWN
    status: Mapped[str] = mapped_column(String(10), server_default=text("'OPEN'"))
    raised_on: Mapped[date | None] = mapped_column(Date)
    agent_reply: Mapped[str] = mapped_column(Text, server_default=text("''"))
    credit_note_no: Mapped[str] = mapped_column(String(60), server_default=text("''"))
    credit_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    credit_date: Mapped[date | None] = mapped_column(Date)
    # the discrepancy record (the admin team's sheet) it is kept in
    record_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("discrepancy_records.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('OPEN','RAISED','ACCEPTED','CREDITED','REJECTED','WITHDRAWN')", name="ck_dispute_status"),
        CheckConstraint("amount > 0", name="ck_dispute_amount"),
    )


class SummaryNote(Base):
    """The explanation typed for a difference of the station summary, for the dates it was shown for."""
    __tablename__ = "summary_notes"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    kind: Mapped[str] = mapped_column(String(20))
    line_key: Mapped[str] = mapped_column(String(200))
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    text: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _now()
    __table_args__ = (UniqueConstraint("station_id", "kind", "line_key", "date_from", "date_to", name="uq_summary_note"),)


class DiscrepancyReview(Base):
    """Where a discrepancy of the transit / tax check stands. Every change is also written to the audit log."""
    __tablename__ = "discrepancy_reviews"
    id: Mapped[uuid.UUID] = _uuid()
    station_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stations.id"))
    month: Mapped[date] = mapped_column(Date)
    key: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(14), server_default=text("'OPEN'"))
    note: Mapped[str] = mapped_column(String(500), server_default=text("''"))
    updated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _now()
    __table_args__ = (UniqueConstraint("station_id", "month", "key", name="uq_discrepancy_review"),
                      CheckConstraint("status IN ('OPEN', 'INVESTIGATING', 'RESOLVED', 'ACCEPTED', 'DELETED')", name="ck_discrepancy_status"))


class SlotMonth(Base):
    """FOCS Main calculation: a month's ground time / slot utilisation report (one row per sector, times in UTC)."""
    __tablename__ = "slot_months"
    id: Mapped[uuid.UUID] = _uuid()
    month: Mapped[date] = mapped_column(Date, unique=True)
    rows: Mapped[list] = mapped_column(JSONB)
    warnings: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    file_name: Mapped[str] = mapped_column(String(200), server_default=text("''"))
    updated_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _now()

"""Authentication, role checks, station scoping and audit helpers shared by all routers."""
import uuid
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import Select
from sqlalchemy.orm import Session

from .db import get_db
from .logging_setup import request_id_var
from .models import AuditLog, User
from .security import COOKIE_NAME, read_token

Db = Annotated[Session, Depends(get_db)]

STATION_ROLES = ("STATION_AGENT", "STATION_MANAGER")
EVERYONE = (*STATION_ROLES, "CONTRACT_TEAM", "HQ_REVIEWER", "APPROVER", "FINANCE", "ADMIN")
CAPABILITIES: dict[str, tuple[str, ...]] = {
    "flight_log.view": EVERYONE,
    "flight_log.edit": STATION_ROLES,
    # The station confirms which services were actually used on each flight and types the name of
    # the person who verified them.
    "flight_log.verify": STATION_ROLES,
    "flight_log.return": ("STATION_MANAGER",),
    # The contract team fixes each station's rates as per contract; costs are worked out from them.
    "rates.view": ("STATION_MANAGER", "CONTRACT_TEAM"),
    "rates.manage": ("CONTRACT_TEAM",),
    "costs.view": ("STATION_AGENT", "STATION_MANAGER", "CONTRACT_TEAM"),
    "admin": ("ADMIN",),
    # FOCS: the flight dispatch day-to-day record and shift handover.
    # Importing H9's monthly transit and POB reports to check a station's transit and point-to-point passengers.
    "transit.import": ("STATION_MANAGER", "CONTRACT_TEAM"),
    # The CAAB passenger reconciliation: the station's staff review it, change the system's figures for it, enter
    # remarks and verify each date.
    "caab_rec.edit": ("STATION_AGENT", "STATION_MANAGER", "CONTRACT_TEAM"),
    "focs.view": ("FLIGHT_DISPATCH",),
    "focs.edit": ("FLIGHT_DISPATCH",),
}


def has_capability(user: User, capability: str) -> bool:
    """The administrator can do everything every other role can, at every station."""
    return user.role == "ADMIN" or user.role in CAPABILITIES[capability]


def capabilities_for(user: User) -> list[str]:
    return sorted(c for c in CAPABILITIES if has_capability(user, c))


PASSWORD_CHANGE_PATHS = {"/api/auth/me", "/api/auth/change-password"}


def get_current_user(request: Request, db: Db) -> User:
    token = request.cookies.get(COOKIE_NAME)
    user_id = read_token(token) if token else None
    if not user_id:
        raise HTTPException(401, "Sign in required")
    user = db.get(User, uuid.UUID(user_id))
    if not user or not user.active:
        raise HTTPException(401, "Sign in required")
    request.state.user_email = user.email or user.username
    if user.must_change_password and request.url.path not in PASSWORD_CHANGE_PATHS:
        raise HTTPException(403, "Choose your own password before continuing.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require(capability: str):
    def dep(user: CurrentUser) -> User:
        if not has_capability(user, capability):
            raise HTTPException(403, "You do not have permission for this action")
        return user
    return Depends(dep)


def sees_all_stations(user: User) -> bool:
    return user.all_stations or user.role in ("ADMIN", "CONTRACT_TEAM")


def station_ids(user: User) -> set[uuid.UUID] | None:
    """None means every station; otherwise the stations the user is assigned to."""
    return None if sees_all_stations(user) else {s.id for s in user.stations}


def scoped(query: Select, column: Any, user: User) -> Select:
    ids = station_ids(user)
    return query if ids is None else query.where(column.in_(ids))


def in_scope(user: User, station_id: uuid.UUID | None) -> bool:
    ids = station_ids(user)
    if ids is None:
        return True
    return station_id is not None and station_id in ids


def ensure_scope(user: User, station_id: uuid.UUID | None) -> None:
    """Out-of-scope records answer 404 so their existence is not disclosed."""
    if not in_scope(user, station_id):
        raise HTTPException(404, "Not found")


def audit(db: Session, user: User | None, action: str, entity_type: str, entity_id: Any,
          station_id: uuid.UUID | None = None, **detail: Any) -> None:
    db.add(AuditLog(
        actor_id=user.id if user else None, actor_email=(user.email or user.username) if user else "system",
        action=action, entity_type=entity_type, entity_id=str(entity_id), station_id=station_id,
        detail={k: (v if isinstance(v, (int, float, bool, type(None), list, dict)) else str(v)) for k, v in detail.items()},
        request_id=request_id_var.get()))

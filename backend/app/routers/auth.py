import hmac
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text

from ..config import get_settings
from ..deps import CurrentUser, Db, audit, capabilities_for, sees_all_stations
from ..models import Station, User
from ..security import (
    COOKIE_NAME, create_token, hash_password, password_problem, temporary_password_problem, verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
MAX_FAILURES, LOCK_MINUTES = 5, 15


class LoginIn(BaseModel):
    email: str = Field(max_length=254)  # username or email
    password: str = Field(max_length=200)


def _set_cookie(response: Response, user: User) -> None:
    s = get_settings()
    response.set_cookie(COOKIE_NAME, create_token(str(user.id)), max_age=s.session_minutes * 60,
                        httponly=True, secure=s.cookie_secure, samesite="lax", path="/")


def demo_mode(db) -> str | None:
    """'stack': the separate demo system. 'loaded': a real system with demo data loaded for testing,
    where demo sign-in covers every demo person except administrators. None: no demo sign-in."""
    s = get_settings()
    if s.is_production:
        return None
    if s.demo_login_enabled:
        return "stack"
    if db.execute(select(User.id).where(User.is_demo.is_(True)).limit(1)).first():
        return "loaded"
    return None


def _demo_people(db, mode: str | None):
    if mode is None:
        return select(User).where(False)
    query = select(User).where(User.is_demo.is_(True), User.active.is_(True))
    return query.where(User.role != "ADMIN") if mode == "loaded" else query


@router.get("/config")
def public_config(db: Db):
    s = get_settings()
    no_users = db.execute(select(User.id).limit(1)).first() is None
    mode = demo_mode(db)
    return {"environment": s.app_env, "demo_login_enabled": mode is not None, "demo_mode": mode,
            "needs_setup": no_users, "setup_enabled": no_users and bool(s.setup_code)}


USERNAME = r"^[A-Za-z0-9._-]{3,60}$"
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class SetupIn(BaseModel):
    setup_code: str = Field(min_length=1, max_length=200)
    full_name: str = Field(min_length=2, max_length=120)
    username: str | None = Field(default=None, pattern=USERNAME)
    email: str | None = Field(default=None, pattern=EMAIL, max_length=254)
    password: str = Field(max_length=200)


@router.post("/setup")
def first_admin(body: SetupIn, db: Db):
    """Create the first administrator. Works only while the system has no users at all, and only
    with the one-time setup code from the server (setup-code.txt on a local install)."""
    s = get_settings()
    if not s.setup_code:
        raise HTTPException(404, "Web setup is turned off. Create the first administrator from the command line.")
    db.execute(text("SELECT pg_advisory_xact_lock(727001)"))  # two people cannot both become the first admin
    if db.execute(select(User.id).limit(1)).first() is not None:
        raise HTTPException(409, "Setup is already complete. Sign in instead.")
    if not hmac.compare_digest(body.setup_code.strip().encode(), s.setup_code.strip().encode()):
        raise HTTPException(403, "That setup code is not correct. Copy it from setup-code.txt in the system folder.")
    if not body.username and not body.email:
        raise HTTPException(422, "Enter a username or an email address to sign in with")
    # A password that does not meet the rule is accepted only as a one-time password: it must be
    # replaced at once, before anything else can be done.
    temporary = password_problem(body.password) is not None
    if problem := (temporary_password_problem(body.password) if temporary else None):
        raise HTTPException(422, problem)
    user = User(email=body.email.strip().lower() if body.email else None,
                username=body.username.strip() if body.username else None, full_name=body.full_name.strip(),
                role="ADMIN", all_stations=True, password_hash=hash_password(body.password), must_change_password=temporary)
    db.add(user)
    db.flush()
    audit(db, user, "user.bootstrap_admin", "user", user.id, email=user.email, username=user.username,
          via="web setup", must_change_password=temporary)
    response = JSONResponse({"ok": True})
    _set_cookie(response, user)
    return response


@router.post("/login")
def login(body: LoginIn, db: Db):
    name = body.email.strip().lower()
    user = db.execute(select(User).where(or_(User.email == name, func.lower(User.username) == name))
                      .with_for_update()).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    denied = JSONResponse({"detail": "Email or password is incorrect, or the account is locked"}, status_code=401)
    if user is None or not user.active or user.is_demo:
        verify_password(body.password, "scrypt$32768$AAAAAAAAAAAAAAAAAAAAAA==$" + "A" * 43 + "=")  # equalise timing
        return denied
    if user.locked_until and user.locked_until > now:
        return denied
    if not verify_password(body.password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILURES:
            user.locked_until, user.failed_logins = now + timedelta(minutes=LOCK_MINUTES), 0
            audit(db, user, "auth.locked", "user", user.id)
        return denied
    user.failed_logins, user.locked_until = 0, None
    audit(db, user, "auth.login", "user", user.id)
    response = JSONResponse({"ok": True})
    _set_cookie(response, user)
    return response


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


@router.post("/change-password")
def change_password(body: ChangePasswordIn, user: CurrentUser, db: Db):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(422, "Your current password is not correct")
    if problem := password_problem(body.new_password):
        raise HTTPException(422, problem)
    if body.new_password == body.current_password:
        raise HTTPException(422, "Choose a password different from the current one")
    user.password_hash, user.must_change_password = hash_password(body.new_password), False
    audit(db, user, "auth.password_changed", "user", user.id)
    return {"ok": True}


@router.post("/logout")
def logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.get("/demo-users")
def demo_users(db: Db):
    mode = demo_mode(db)
    if mode is None:
        raise HTTPException(404, "Not found")
    users = db.execute(_demo_people(db, mode).order_by(User.role, User.full_name)).scalars()
    return [{"id": str(u.id), "full_name": u.full_name, "role": u.role,
             "stations": "All stations" if u.all_stations else ", ".join(sorted(s.code for s in u.stations))} for u in users]


class DemoIn(BaseModel):
    user_id: uuid.UUID


@router.post("/demo-login")
def demo_login(body: DemoIn, db: Db):
    mode = demo_mode(db)
    user = db.execute(_demo_people(db, mode).where(User.id == body.user_id)).scalar_one_or_none()
    if user is None:
        raise HTTPException(404, "Not found")
    audit(db, user, "auth.demo_login", "user", user.id)
    response = JSONResponse({"ok": True})
    _set_cookie(response, user)
    return response


@router.get("/me")
def me(user: CurrentUser, db: Db):
    stations = user.stations if not sees_all_stations(user) else list(
        db.execute(select(Station).where(Station.active.is_(True))).scalars())
    return {
        "id": str(user.id), "email": user.email, "username": user.username, "full_name": user.full_name, "role": user.role,
        "must_change_password": user.must_change_password,
        "all_stations": sees_all_stations(user), "capabilities": capabilities_for(user),
        "stations": [{"id": str(s.id), "code": s.code, "name": s.name, "timezone": s.timezone}
                     for s in sorted(stations, key=lambda s: s.code)],
        "permissions": [{"currency": p.currency, "approve_limit": str(p.approve_limit) if p.approve_limit is not None else None,
                         "can_handoff": p.can_handoff} for p in user.permissions],
        "environment": get_settings().app_env,
        "demo": demo_mode(db),
    }

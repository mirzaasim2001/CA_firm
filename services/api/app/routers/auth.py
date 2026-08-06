from fastapi import APIRouter, HTTPException, Response, status

from .. import db, security
from ..config import settings
from ..models import BootstrapRequest, LoginRequest, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/state")
async def auth_state() -> dict:
    """Lets the UI know whether it should show login or first-run setup."""
    count = await db.fetchval("SELECT count(*) FROM app_user")
    return {"initialised": count > 0}


@router.post("/bootstrap", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def bootstrap(body: BootstrapRequest) -> UserOut:
    """Create the first user. Closed permanently once one exists."""
    existing = await db.fetchval("SELECT count(*) FROM app_user")
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Already initialised. Use /auth/login.",
        )

    row = await db.fetchrow(
        """
        INSERT INTO app_user (email, full_name, password_hash, membership_no)
        VALUES ($1, $2, $3, $4)
        RETURNING id, email, full_name, membership_no
        """,
        body.email.strip().lower(),
        body.full_name.strip(),
        security.hash_password(body.password),
        body.membership_no,
    )
    return UserOut(**dict(row))


@router.post("/login")
async def login(body: LoginRequest, response: Response) -> dict:
    row = await db.fetchrow(
        "SELECT id, email, full_name, password_hash FROM app_user WHERE email = $1",
        body.email.strip().lower(),
    )

    # Verify even when the user is missing, so a wrong email and a wrong password
    # take the same time and can't be told apart.
    stored = row["password_hash"] if row else "scrypt$AAAA$AAAA"
    ok = security.verify_password(body.password, stored)

    if not row or not ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = security.issue_token(str(row["id"]))
    response.set_cookie(
        security.SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        max_age=settings.session_ttl_seconds,
        path="/",
    )
    return {
        "ok": True,
        "user": {
            "id": str(row["id"]),
            "email": row["email"],
            "full_name": row["full_name"],
        },
        "token": token,
    }


@router.post("/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(security.SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me", response_model=UserOut)
async def me(user: dict = security.CurrentUser) -> UserOut:
    return UserOut(**user)

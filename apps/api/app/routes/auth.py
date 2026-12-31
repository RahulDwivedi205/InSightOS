"""Sign-up, log-in, token refresh, log-out, password change and reset, email verification.

Routes apply the rate limits and send emails; accounts and sessions are handled in
app.auth.service.
"""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.auth import service
from app.auth.deps import AuthenticatedUser, get_current_user
from app.auth.ratelimit import get_rate_limiter
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.http import client_ip
from app.db.session import get_db
from app.schemas.auth import (
    EmailVerifyIn,
    LoginIn,
    PasswordChangeIn,
    PasswordForgotIn,
    PasswordResetIn,
    RefreshIn,
    SignupIn,
    TokensOut,
    UserOut,
)
from app.services import demo
from app.services.demo import GuestTokensOut
from app.services.email import EmailMessage, send_email

router = APIRouter(prefix="/auth", tags=["auth"])

# Attempts per window. Per-IP caps volume; per-email caps guessing one account's password.
LOGIN_IP_LIMIT, LOGIN_EMAIL_FAILURES, LOGIN_WINDOW = 30, 10, 15 * 60
SIGNUP_IP_LIMIT, SIGNUP_WINDOW = 10, 60 * 60
REFRESH_IP_LIMIT, REFRESH_WINDOW = 120, 15 * 60
# Emailed links: per address caps mail sent to one inbox, per IP caps volume.
EMAIL_ADDRESS_LIMIT, EMAIL_IP_LIMIT, EMAIL_WINDOW = 3, 20, 60 * 60
RESET_IP_LIMIT, RESET_WINDOW = 30, 15 * 60

BAD_CREDENTIALS = AppError(401, "invalid_credentials", "Incorrect email or password.")

Db = Annotated[Session, Depends(get_db)]
LiveSettings = Annotated[Settings, Depends(get_settings)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]


def _client_ip(request: Request) -> str:
    return client_ip(request, get_settings())


def _agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def _send_after_response(tasks: BackgroundTasks, settings: Settings, message: EmailMessage) -> None:
    if settings.vercel:
        # A function may be frozen as soon as its response is sent: send before responding.
        send_email(settings, message)
    else:
        tasks.add_task(send_email, settings, message)


def _limit(settings: Settings, key: str, limit: int, window: int) -> None:
    if get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url).hit(key, window) > limit:
        raise AppError(429, "too_many_attempts", "Too many attempts. Wait a few minutes and try again.",
                       headers={"Retry-After": str(window)})


@router.post("/signup", response_model=TokensOut, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupIn, request: Request, tasks: BackgroundTasks, db: Db, settings: LiveSettings) -> TokensOut:
    _limit(settings, f"signup:ip:{_client_ip(request)}", SIGNUP_IP_LIMIT, SIGNUP_WINDOW)
    tokens, verification = service.signup(
        db, payload.email, payload.password, payload.display_name, settings, _agent(request)
    )
    _send_after_response(tasks, settings, verification)
    return tokens


@router.post("/login", response_model=TokensOut)
def login(payload: LoginIn, request: Request, db: Db, settings: LiveSettings) -> TokensOut:
    limiter = get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url)
    email = payload.email.strip().lower()
    _limit(settings, f"login:ip:{_client_ip(request)}", LOGIN_IP_LIMIT, LOGIN_WINDOW)
    failures_key = f"login:fail:{email}"
    if limiter.count(failures_key) >= LOGIN_EMAIL_FAILURES:
        raise AppError(429, "too_many_attempts", "Too many failed attempts. Wait 15 minutes and try again.",
                       headers={"Retry-After": str(LOGIN_WINDOW)})
    user = service.authenticate(db, email, payload.password)
    if user is None:
        limiter.hit(failures_key, LOGIN_WINDOW)
        raise BAD_CREDENTIALS
    return service.sign_in(db, user, payload.password, settings, _agent(request))


@router.post("/guest", response_model=GuestTokensOut, status_code=status.HTTP_201_CREATED)
def guest(request: Request, db: Db, settings: LiveSettings) -> GuestTokensOut:
    """Start a read-only visit of the synthetic demo store: no email, no password, expires after
    GUEST_SESSION_HOURS, and only ever the free rule-based analyst."""
    _limit(settings, f"guest:ip:{_client_ip(request)}", settings.guest_signups_per_ip_hour, 60 * 60)
    return demo.create_guest(db, settings, _agent(request))


@router.post("/refresh", response_model=TokensOut)
def refresh(payload: RefreshIn, request: Request, db: Db, settings: LiveSettings) -> TokensOut:
    _limit(settings, f"refresh:ip:{_client_ip(request)}", REFRESH_IP_LIMIT, REFRESH_WINDOW)
    return service.rotate_refresh_token(db, payload.refresh_token, settings, _agent(request))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: RefreshIn, db: Db) -> Response:
    """Ends this device's session. Idempotent; the short-lived access token simply expires."""
    service.logout(db, payload.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser, db: Db) -> UserOut:
    row = service.get_user(db, user.user_id)
    if row is None:
        raise AppError(401, "invalid_token", "Missing or invalid authentication token.")
    return service.user_out(row)


@router.post("/password", response_model=TokensOut)
def change_password(
    payload: PasswordChangeIn, request: Request, user: CurrentUser, db: Db, settings: LiveSettings
) -> TokensOut:
    """Changes the password and signs every other device out."""
    _limit(settings, f"password:user:{user.user_id}", LOGIN_EMAIL_FAILURES, LOGIN_WINDOW)
    return service.change_password(
        db, user.user_id, payload.current_password, payload.new_password, settings, _agent(request)
    )


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    payload: PasswordForgotIn, request: Request, tasks: BackgroundTasks, db: Db, settings: LiveSettings
) -> dict:
    """Emails a reset link if the address has an account. The reply is the same either way, so
    it never tells a caller which addresses are registered."""
    email = payload.email.strip().lower()
    _limit(settings, f"forgot:ip:{_client_ip(request)}", EMAIL_IP_LIMIT, EMAIL_WINDOW)
    limiter = get_rate_limiter(settings.auth_rate_limit_backend, settings.redis_url)
    if limiter.hit(f"forgot:email:{email}", EMAIL_WINDOW) <= EMAIL_ADDRESS_LIMIT:
        message = service.password_reset_email(db, email, settings)
        if message is not None:
            _send_after_response(tasks, settings, message)
    return {"status": "sent"}


@router.post("/password/reset", response_model=TokensOut)
def reset_password(payload: PasswordResetIn, request: Request, db: Db, settings: LiveSettings) -> TokensOut:
    """Sets a new password from an emailed link, signs every device out, and signs this one in."""
    _limit(settings, f"reset:ip:{_client_ip(request)}", RESET_IP_LIMIT, RESET_WINDOW)
    return service.reset_password(db, payload.token, payload.new_password, settings, _agent(request))


@router.post("/email/verify", response_model=UserOut)
def verify_email(payload: EmailVerifyIn, request: Request, db: Db, settings: LiveSettings) -> UserOut:
    _limit(settings, f"verify:ip:{_client_ip(request)}", RESET_IP_LIMIT, RESET_WINDOW)
    return service.verify_email(db, payload.token)


@router.post("/email/resend-verification", status_code=status.HTTP_202_ACCEPTED)
def resend_verification(tasks: BackgroundTasks, user: CurrentUser, db: Db, settings: LiveSettings) -> dict:
    row = service.get_user(db, user.user_id)
    if row is None or not row.email:
        raise AppError(400, "no_email", "This account has no email address.")
    if row.email_verified_at is not None:
        return {"status": "already_verified"}
    _limit(settings, f"verify:user:{row.id}", EMAIL_ADDRESS_LIMIT, EMAIL_WINDOW)
    _send_after_response(tasks, settings, service.new_verification_email(db, row, settings))
    return {"status": "sent"}

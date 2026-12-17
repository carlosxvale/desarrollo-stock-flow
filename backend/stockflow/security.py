from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from stockflow.config import settings
from stockflow.database import get_db
from stockflow.models import AuthSession, User

password_hash = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)
SESSION_IDLE_TIMEOUT = timedelta(minutes=5)
SESSION_IDLE_TIMEOUT_MINUTES = 5


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def create_access_token(user: User, session_id: str) -> str:
    expires = datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode(
        {"sub": str(user.id), "exp": expires, "role": user.role, "sid": session_id},
        settings.jwt_secret_key,
        algorithm="HS256",
    )


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Autenticación requerida",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret_key, algorithms=["HS256"])
        user_id = int(payload["sub"])
        session_id = payload["sid"]
        if not isinstance(session_id, str):
            raise ValueError("Invalid session id")
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized from None
    auth_session = db.get(AuthSession, session_id)
    if auth_session is None or auth_session.user_id != user_id:
        raise unauthorized
    now = datetime.now(UTC)
    last_activity = auth_session.last_activity_at
    if last_activity.tzinfo is None:
        last_activity = last_activity.replace(tzinfo=UTC)
    if now - last_activity > SESSION_IDLE_TIMEOUT:
        db.delete(auth_session)
        db.commit()
        raise unauthorized
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.active or user.status != "APROBADA":
        raise unauthorized
    if now - last_activity >= timedelta(seconds=30):
        auth_session.last_activity_at = now
        db.commit()
    request.state.auth_session_id = session_id
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "ADMIN_TOTAL":
        raise HTTPException(status_code=403, detail="Se requiere el rol ADMIN_TOTAL")
    return user

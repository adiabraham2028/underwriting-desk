from datetime import datetime, timedelta, timezone
import uuid
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession
from config import settings
from database import get_db
from models.user import User

security = HTTPBearer()


def create_access_token(data: dict) -> str:
    return jwt.encode(
        dict(data, exp=datetime.now(timezone.utc) + timedelta(hours=24)),
        settings.JWT_SECRET,
        algorithm="HS256",
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    try:
        payload = jwt.decode(credentials.credentials, settings.JWT_SECRET, algorithms=["HS256"])
        user = await db.get(User, uuid.UUID(payload["sub"]))
    except (JWTError, ValueError, TypeError, KeyError, AttributeError):
        user = None
    if not user or not user.is_active:
        raise HTTPException(401, "Reopen the desktop workspace.")
    return user


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "admin":
        raise HTTPException(403, "Admin access required")
    return current_user


def get_tenant_id(current_user: User):
    return current_user.id

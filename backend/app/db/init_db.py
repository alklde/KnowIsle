from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.db.models import User

logger = get_logger(__name__)


async def ensure_admin(db: AsyncSession) -> None:
    result = await db.execute(select(User).limit(1))
    if result.scalar_one_or_none() is not None:
        return
    if not settings.admin_password:
        logger.warning(
            "no users exist and ADMIN_PASSWORD is empty; create an account through "
            "the first-user registration flow or set ADMIN_PASSWORD"
        )
        return
    admin = User(
        username=settings.admin_username,
        password_hash=hash_password(settings.admin_password),
        role="admin",
    )
    db.add(admin)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        logger.info("another replica created the initial admin; continuing")
        return
    logger.info("created initial admin user: %s", settings.admin_username)

"""Make the account named by FIRST_SUPERUSER_EMAIL an administrator at start-up.

Only an account whose owner has proved they hold the address counts: one that
verified its email, or signed in with Google or Microsoft. Without that rule,
anyone who registered the address first, or changed their own account's
address to it, became an administrator at the next restart.
"""

import logging

from sqlalchemy import func, select
from sqlalchemy import update as sa_update

from ui.backend.auth.audit import write_audit_event
from ui.backend.auth.models import User

logger = logging.getLogger(__name__)


async def promote_first_superuser(session_factory, email: str) -> bool:
    """Make the verified account registered with EMAIL an administrator.

    Returns True when an account was promoted by this call.
    """
    address = email.strip().lower()
    if not address:
        return False
    async with session_factory() as session:
        result = await session.execute(
            select(User).where(func.lower(User.email) == address)
        )
        user = result.scalars().first()
        if user is None:
            logger.info(
                "FIRST_SUPERUSER_EMAIL: no account with that address yet; "
                "it is made an administrator at the first restart after it "
                "signs in."
            )
            return False
        if user.is_superuser:
            return False
        if not user.is_verified:
            logger.warning(
                "FIRST_SUPERUSER_EMAIL: the account with that address hasn't "
                "verified it, so it was not made an administrator. It is made "
                "one at the first restart after it verifies the address or "
                "signs in with Google or Microsoft."
            )
            return False
        user_id, user_email = user.id, user.email
        await session.execute(
            sa_update(User).where(User.id == user_id).values(is_superuser=True)
        )
        await session.commit()
    logger.info("FIRST_SUPERUSER_EMAIL: made the account an administrator.")
    await write_audit_event(
        "admin_granted",
        user_id=user_id,
        user_email=user_email,
        details={"by": "FIRST_SUPERUSER_EMAIL"},
    )
    return True

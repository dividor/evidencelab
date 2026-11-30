"""Count what semantic highlighting spends without logging each call.

Highlighting asks a model once for every passage a person looks at: a brief
with many cited sentences asks dozens of times a second. Each call used to
write its own activity row, so the Activity tab filled with thousands of rows
that were nothing a person did.

A call's tokens and cost are now added to one running total for the person
and the day. The total is an activity row of type ``highlight``, so the LLM
Usage tab and the daily AI limit still count highlighting, and the Activity
tab leaves these rows out (``not_usage_only``).
"""

import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func

from ui.backend.auth.models import UserActivity
from ui.backend.services.usage_recorder import schedule_llm_usage_recording

HIGHLIGHT_TYPE = "highlight"

# Activity rows that only hold usage totals for the LLM Usage tab.
USAGE_ONLY_TYPES = (HIGHLIGHT_TYPE,)

_LABEL = "Semantic highlighting (total for the day)"
_NO_OWNER = "anonymous"


def not_usage_only() -> Any:
    """Filter that keeps usage-only rows out of a list of what people did."""
    row_type = func.coalesce(UserActivity.filters["type"].astext, "")
    return row_type.notin_(USAGE_ONLY_TYPES)


def daily_total_id(owner: str, day: date) -> uuid.UUID:
    """The id of OWNER's highlighting total for DAY; the same on every call."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"highlight-total:{owner}:{day.isoformat()}")


def record_highlight_usage(
    usage: Dict[str, Any],
    user_id: Optional[uuid.UUID],
    session_id: Optional[str],
    now: Optional[datetime] = None,
) -> None:
    """Add one highlight call's usage to its owner's total for the UTC day.

    The owner is the signed-in user, else the browser session, else everyone
    with neither. Runs in the background and never raises, so it cannot slow
    or fail the highlight response.
    """
    day = (now or datetime.now(timezone.utc)).date()
    owner = str(user_id) if user_id else (session_id or _NO_OWNER)
    schedule_llm_usage_recording(
        usage=usage,
        activity_type=HIGHLIGHT_TYPE,
        query=_LABEL,
        user_id=user_id,
        session_id=session_id,
        search_id=daily_total_id(owner, day),
        # The id is made here, not sent by the browser, so the total with no
        # owner can be found by its id alone.
        server_owned=True,
    )

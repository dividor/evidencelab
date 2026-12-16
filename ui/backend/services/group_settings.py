"""Per-group settings as one user sees them.

A group's ``search_settings`` JSONB holds the overrides an administrator set
on the Group Settings screen. A user may belong to several groups, so the
settings they get are merged here; both the ``/users/me/effective-settings``
route and the API features that apply a group setting server-side (the
brief Fact Checker's highlighted verdicts) read them through this module,
so every consumer gets the same answer.

When several groups set the same thing, a named group wins over the default
group, and between named groups the first by name wins. :func:`user_groups`
returns the groups in that order.
"""

import uuid
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ui.backend.auth.models import UserGroup, UserGroupMember

# Main feature tabs that a group can show/hide and relabel.
TAB_KEYS = ("search", "assistant", "brief", "heatmap")
PERSONAL_IMPACT_SETTING = "personalEnvironmentalImpact"
ASSISTANT_SETTINGS_KEY = "assistant"
BRIEF_SECTION_PROMPT_KEY = "briefSectionPrompt"
BRIEF_CITATION_CHECK_KEY = "briefCitationCheck"
CITATION_CHECK_DEFAULT = True


def personal_impact_enabled(settings: dict) -> bool:
    """Personal impact is available unless a group explicitly turns it off."""
    return settings.get(PERSONAL_IMPACT_SETTING) is not False


def merge_tabs(tab_configs: Sequence[dict]) -> dict:
    """Union per-group tab visibility/labels.

    ``tab_configs`` is each group's ``search_settings['tabs']`` dict, in the
    order :func:`user_groups` returns the groups: named groups by name, then the
    default group. A tab is **enabled if any group enables it**; its label comes
    from the first enabling group that sets a non-empty label, else ``None``
    (the frontend then uses its default label).
    """
    result: dict = {}
    for tab in TAB_KEYS:
        enabled = False
        label = None
        for cfg in tab_configs:
            entry = cfg.get(tab) or {}
            if entry.get("enabled"):
                enabled = True
                if label is None:
                    candidate = (entry.get("label") or "").strip()
                    if candidate:
                        label = candidate
        result[tab] = {"enabled": enabled, "label": label}
    return result


def _merge_assistant_default_mode(merged: dict, settings: dict) -> None:
    assistant = settings.get(ASSISTANT_SETTINGS_KEY)
    if isinstance(assistant, dict):
        default_mode = assistant.get("deepResearchByDefault")
        if isinstance(default_mode, bool):
            merged.setdefault("assistantDeepResearchByDefault", default_mode)


def merge_group_settings(groups: Sequence) -> dict:
    """Merge search_settings from multiple groups (the first group to set a key wins).

    ``groups`` must be in the order :func:`user_groups` returns them, named
    groups by name and then the default group, so the default group supplies a
    setting only when no named group sets it.

    The ``tabs`` key is special-cased: instead of first-non-null, it is unioned
    across groups (see :func:`merge_tabs`) so a feature tab shows if *any* group
    enables it. ``tabs`` is only present in the result when at least one group
    configured it.
    """
    merged: dict = {}
    tab_configs: list = []
    for group in groups:
        settings = group.search_settings
        if not settings:
            continue
        _merge_assistant_default_mode(merged, settings)
        for key, value in settings.items():
            if key == "tabs":
                if isinstance(value, dict):
                    tab_configs.append(value)
                continue
            if key not in (
                ASSISTANT_SETTINGS_KEY,
                BRIEF_SECTION_PROMPT_KEY,
                BRIEF_CITATION_CHECK_KEY,
            ):
                merged.setdefault(key, value)
    if tab_configs:
        merged["tabs"] = merge_tabs(tab_configs)
    return merged


async def user_groups(session: AsyncSession, user_id: uuid.UUID) -> Sequence[UserGroup]:
    """The groups a user belongs to, highest priority first: named groups by
    name, then the default group, whatever it is called."""
    stmt = (
        select(UserGroup)
        .join(UserGroupMember, UserGroupMember.group_id == UserGroup.id)
        .where(UserGroupMember.user_id == user_id)
        .order_by(UserGroup.is_default, UserGroup.name)
    )
    return (await session.execute(stmt)).scalars().all()


async def user_effective_settings(session: AsyncSession, user_id: uuid.UUID) -> dict:
    """The merged settings of every group the user belongs to: only the
    overridden keys, an empty dict when nothing is overridden."""
    return merge_group_settings(await user_groups(session, user_id))

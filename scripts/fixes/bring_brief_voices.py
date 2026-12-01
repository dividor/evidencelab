#!/usr/bin/env python3
"""Give the named owners' briefs and templates the voices they name (dry run by default).

Before voice & tone profiles went with a brief or template, copying one kept
links to profiles the new owner could not use, and sharing a brief did not
share its profiles. Those sections were then written without a voice. This
applies today's rules (ui/backend/services/brief_voices.py) to what the named
owners already have:

- A brief or template that names a profile its owner cannot use names the
  owner's own copy instead: a profile they own with the same name and
  instructions, or else a new copy. The brief gets a version for the change.
- The owner's profiles that a shared brief or template uses are shared with
  the people and groups it is shared with.

Only the owners named are changed. Nothing is written without ``--apply``.
Run it where the API runs, from the repo root, so it uses the API's database
settings:

    python scripts/fixes/bring_brief_voices.py --owner a@example.org
    python scripts/fixes/bring_brief_voices.py --owner a@example.org --apply
"""

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from ui.backend.auth.models import (  # noqa: E402
    Brief,
    BriefShare,
    BriefTemplate,
    BriefTemplateShare,
    User,
    VoiceProfile,
)
from ui.backend.services.brief_sharing import item_share_targets  # noqa: E402
from ui.backend.services.brief_voices import (  # noqa: E402
    VoiceMap,
    brief_voice_ids,
    relink_brief_content,
    relink_headings,
    relinked,
    share_owned_voices,
    template_voice_ids,
    voices_for_owner,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--owner",
        action="append",
        required=True,
        help="Email of an owner whose briefs and templates to fix; repeat for more.",
    )
    parser.add_argument(
        "--apply", action="store_true", help="Write the changes (default: report)."
    )
    return parser.parse_args(argv)


async def _names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(
        select(VoiceProfile.id, VoiceProfile.name).where(VoiceProfile.id.in_(ids))
    )
    return {row[0]: row[1] for row in rows.all()}


async def _describe(session: AsyncSession, label: str, changed: VoiceMap) -> list[str]:
    names = await _names(session, set(changed))
    return [
        f"{label}: “{names.get(old, old)}” → the owner's own copy ({new})"
        for old, new in changed.items()
    ]


async def fix_briefs(session: AsyncSession, owner: User) -> list[str]:
    """Relink and share the voices of every brief ``owner`` owns."""
    from ui.backend.routes.brief_central import store_brief_content

    report: list[str] = []
    briefs = await session.scalars(select(Brief).where(Brief.user_id == owner.id))
    for brief in briefs.all():
        named = brief_voice_ids(brief.content or {})
        if brief.voice_profile_id:
            named.add(brief.voice_profile_id)
        voices = await voices_for_owner(session, owner, named)
        changed = {old: new for old, new in voices.items() if old != new}
        if changed:
            report += await _describe(session, f"Brief “{brief.title}”", changed)
            brief.voice_profile_id = relinked(brief.voice_profile_id, changed)
            content = relink_brief_content(brief.content or {}, changed)
            await store_brief_content(session, brief, content, owner)
        readers = await item_share_targets(
            session, BriefShare, BriefShare.brief_id, brief.id
        )
        shared = await share_owned_voices(session, owner, set(voices.values()), readers)
        if shared:
            report.append(
                f"Brief “{brief.title}”: {shared} voice shares for its readers"
            )
    return report


async def fix_templates(session: AsyncSession, owner: User) -> list[str]:
    """Relink and share the voices of every template ``owner`` owns."""
    report: list[str] = []
    templates = await session.scalars(
        select(BriefTemplate).where(BriefTemplate.user_id == owner.id)
    )
    for template in templates.all():
        named = template_voice_ids(template.headings, template.voice_profile_id)
        voices = await voices_for_owner(session, owner, named)
        changed = {old: new for old, new in voices.items() if old != new}
        if changed:
            report += await _describe(session, f"Template “{template.name}”", changed)
            template.voice_profile_id = relinked(template.voice_profile_id, changed)
            template.headings = relink_headings(template.headings, changed)
        recipients = await item_share_targets(
            session, BriefTemplateShare, BriefTemplateShare.template_id, template.id
        )
        shared = await share_owned_voices(
            session, owner, set(voices.values()), recipients
        )
        if shared:
            report.append(
                f"Template “{template.name}”: {shared} voice shares for its readers"
            )
    return report


async def fix_owner(session: AsyncSession, email: str) -> list[str]:
    """Fix one owner's briefs and templates; raises if there is no such user."""
    result = await session.execute(
        select(User).where(func.lower(User.email) == email.lower())
    )
    owner = result.scalars().first()
    if owner is None:
        raise SystemExit(f"No user with the email {email}")
    return await fix_briefs(session, owner) + await fix_templates(session, owner)


async def run(emails: list[str], apply: bool) -> None:
    from ui.backend.auth.db import engine

    for email in emails:
        async with engine.connect() as conn:
            outer = await conn.begin()
            # A brief's save commits; inside this outer transaction each commit
            # is a savepoint, so a dry run can roll everything back.
            session = AsyncSession(
                bind=conn,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            report = await fix_owner(session, email)
            await session.close()
            if apply:
                await outer.commit()
            else:
                await outer.rollback()
        outcome = "written" if apply else "found, not written"
        print(f"{email}: {len(report)} changes {outcome}")
        for line in report:
            print(f"  {line}")
    if not apply:
        print("Dry run: nothing was written. Add --apply to write these changes.")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    asyncio.run(run(args.owner, args.apply))


if __name__ == "__main__":
    main()

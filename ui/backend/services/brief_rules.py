"""The Brief writer's rules that an administrator can switch off per group.

Group Settings > Brief lists every rule in :data:`BRIEF_RULES` and stores the
ones an administrator changed in the group's ``search_settings`` under
:data:`BRIEF_RULES_KEY`, as ``{rule key: true or false}``. A rule nobody
changed is on. The automatic citation check is listed as a rule too, but keeps
its own setting (``briefCitationCheck``), which the Assistant also reads.

The server decides which rules apply: the Brief route resolves them from the
user's groups (:func:`brief_rules_for_groups`) and the research workflow makes
them active while it writes a section (:func:`applying_brief_rules`). The
writer's code asks :func:`brief_rule_on` at each decision point. Outside a
Brief section every rule is on.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterator, Sequence

from fastapi import HTTPException

BRIEF_RULES_KEY = "briefRules"
# The citation check keeps the setting it had before the rules existed.
CITATION_CHECK_RULE = "citationCheck"
CITATION_CHECK_SETTING = "briefCitationCheck"

PICKED_SENTENCES = "pickedSentences"
FIRST_TWELVE_PASSAGES = "firstTwelvePassages"
DROP_UNCITED = "dropUncited"
ADD_MISSING_CITATIONS = "addMissingCitations"
QUOTES_IN_PASSAGE = "quotesInPassage"
DROP_REPEATS_IN_SECTION = "dropRepeatsInSection"
DROP_REPEATS_ACROSS_SECTIONS = "dropRepeatsAcrossSections"
SCOPE_REVIEW = "scopeReview"
SOURCE_NAMES = "sourceNames"
EDITORIAL_REVIEW = "editorialReview"
CITED_OPENING = "citedOpening"
WITHHOLD_FAILED = "withholdFailed"
TRIM_LISTED_SENTENCES = "trimListedSentences"
CUT_TO_TARGET = "cutToTarget"
REWRITE_LONG = "rewriteLong"
LENGTHEN_SHORT = "lengthenShort"
SECOND_ATTEMPT = "secondAttempt"
NUMBERED_HEADINGS = "numberedHeadings"
LIST_INTRODUCTIONS = "listIntroductions"
ORPHAN_INTRODUCTIONS = "orphanIntroductions"
ADDITION_UNDER_HEADING = "additionUnderHeading"


@dataclass(frozen=True)
class BriefRule:
    """One rule as Group Settings shows it."""

    key: str
    group: str
    name: str
    when_on: str
    when_off: str
    needs: str | None = None
    # A rule stored in its own group setting instead of in briefRules.
    setting: str | None = None


_EVIDENCE = "What the writer is given"
_SENTENCES = "What each sentence must pass"
_CHECKS = "Checks by a second model call"
_REVIEW = "Editorial review"
_LENGTH = "Length"
_LAYOUT = "Headings and lists"

BRIEF_RULES: tuple[BriefRule, ...] = (
    BriefRule(
        PICKED_SENTENCES,
        _EVIDENCE,
        "Give the writer picked sentences only",
        "A first step picks the useful sentences from each passage, and the writer "
        "sees only those.",
        "The writer sees every sentence of each passage the first step found "
        "relevant. Sections take longer and cost more.",
    ),
    BriefRule(
        FIRST_TWELVE_PASSAGES,
        _EVIDENCE,
        "Start with 12 passages",
        "The first draft uses the 12 best passages from the first search, two per "
        "report at most where it can. More passages are added only for a rewrite.",
        "Every passage the first search returned goes to the first draft. That can "
        "be 200 passages, which makes a section much slower and costlier.",
    ),
    BriefRule(
        DROP_UNCITED,
        _SENTENCES,
        "Drop sentences that have no citation",
        "A sentence that does not cite a passage is removed from the section.",
        "Sentences without a citation stay in the section. Readers cannot check them "
        "against a source.",
    ),
    BriefRule(
        ADD_MISSING_CITATIONS,
        _SENTENCES,
        "Try to add a missing citation first",
        "Before a sentence without a citation is judged, a model call looks for the "
        "picked source sentence it came from and adds that citation.",
        "Sentences are judged with the citations the writer gave them.",
    ),
    BriefRule(
        QUOTES_IN_PASSAGE,
        _SENTENCES,
        "Require the supporting words to be in the passage",
        "When the citation check accepts a sentence, the words it gives as support "
        "must be found in the cited passage, or the sentence is removed.",
        "A sentence the citation check accepts stays, even if the words it gave as "
        "support cannot be found in the passage.",
        needs=CITATION_CHECK_RULE,
    ),
    BriefRule(
        DROP_REPEATS_IN_SECTION,
        _SENTENCES,
        "Drop a finding repeated inside the section",
        "If the section states the same finding twice, the repeat is removed. A "
        "model call compares the findings.",
        "Repeated findings stay.",
    ),
    BriefRule(
        DROP_REPEATS_ACROSS_SECTIONS,
        _SENTENCES,
        "Drop a finding already written in another section",
        "A finding that another section of the brief already states is removed, and "
        "the writer is told which findings other sections hold.",
        "The same finding can appear in several sections.",
    ),
    BriefRule(
        SCOPE_REVIEW,
        _CHECKS,
        "Check that each finding belongs to this section",
        "A model call checks each finding against the section's heading and prompts. "
        "A finding that answers another question is reworded to fit, or removed.",
        "Findings stay even if they answer another section's question.",
        needs=CITATION_CHECK_RULE,
    ),
    BriefRule(
        CITATION_CHECK_RULE,
        _CHECKS,
        "Check each sentence against its passage",
        "A model call reads each cited passage and keeps only the sentences it "
        "supports. This is the automatic citation check.",
        "Sentences are not checked against their passages.",
        setting=CITATION_CHECK_SETTING,
    ),
    BriefRule(
        SOURCE_NAMES,
        _CHECKS,
        "Remove sentences that name the wrong country or report stage",
        "A sentence that names a country, or a stage such as a baseline or final "
        "evaluation, that its cited report is not about is removed.",
        "Such sentences stay.",
        needs=CITATION_CHECK_RULE,
    ),
    BriefRule(
        EDITORIAL_REVIEW,
        _REVIEW,
        "Review the draft against the author's prompts",
        "A model call reads the draft against the document prompt, the section prompt "
        "and the voice, and can ask the writer for one rewrite.",
        "The draft is not reviewed or rewritten.",
    ),
    BriefRule(
        CITED_OPENING,
        _REVIEW,
        "Require a cited finding as the opening sentence",
        "The first sentence under the heading must cite a passage, or the review "
        "asks for a rewrite.",
        "Any opening sentence is accepted.",
        needs=EDITORIAL_REVIEW,
    ),
    BriefRule(
        WITHHOLD_FAILED,
        _REVIEW,
        "Withhold a section that fails the final review",
        "If the rewrite still fails the review, the section is not written and the "
        "page says so.",
        "The section is written anyway. The review's complaints are written to the "
        "server log.",
        needs=EDITORIAL_REVIEW,
    ),
    BriefRule(
        TRIM_LISTED_SENTENCES,
        _REVIEW,
        "Try removing the sentences the review listed",
        "Before a failed section is withheld, the sentences the review listed are "
        "removed and the rest is reviewed again.",
        "A section that fails the final review goes straight to the rule above.",
        needs=EDITORIAL_REVIEW,
    ),
    BriefRule(
        CUT_TO_TARGET,
        _LENGTH,
        "Cut the section at the word target",
        "The section ends at the sentence nearest the word target.",
        "The section keeps the length the writer gave it.",
    ),
    BriefRule(
        REWRITE_LONG,
        _LENGTH,
        "Rewrite a draft that is more than 15% over the target",
        "A first draft more than 15% over the word target goes back to the writer "
        "once, to shorten.",
        "Long drafts are not sent back for length.",
        needs=SECOND_ATTEMPT,
    ),
    BriefRule(
        LENGTHEN_SHORT,
        _LENGTH,
        "Lengthen a section that is more than 15% under the target",
        "A short section is rewritten once with more passages, and if it is still "
        "short, one paragraph is added.",
        "Short sections stay short.",
    ),
    BriefRule(
        SECOND_ATTEMPT,
        _LENGTH,
        "Give the writer a second attempt",
        "If the first draft has a citation that cannot be placed, or is too long or "
        "too short, the writer gets one more try.",
        "The writer gets one attempt.",
    ),
    BriefRule(
        NUMBERED_HEADINGS,
        _LAYOUT,
        "Keep numbered headings whole",
        'A heading such as "### 1. Coverage" counts as one heading.',
        'The heading is split at "1." and its title is read as a sentence without a '
        "citation. Sections from models that number their headings can come back "
        "empty.",
    ),
    BriefRule(
        LIST_INTRODUCTIONS,
        _LAYOUT,
        "Treat a line that introduces a list as a label",
        'A line such as "The programme should:" directly above a list is kept as a '
        "label, without a citation.",
        "The line is treated as a finding: it gets a citation added, or it is "
        "removed.",
    ),
    BriefRule(
        ORPHAN_INTRODUCTIONS,
        _LAYOUT,
        "Remove a list introduction left without its list",
        "If every item of a list was removed, the line that introduced the list is "
        "removed too.",
        "The introduction stays without its list.",
        needs=LIST_INTRODUCTIONS,
    ),
    BriefRule(
        ADDITION_UNDER_HEADING,
        _LAYOUT,
        "Put an added paragraph under its own heading",
        "A paragraph added to lengthen a section goes under the heading it "
        "continues, without repeating that heading.",
        "The added paragraph is put at the end of the section with its headings "
        "repeated.",
    ),
)

# The rules stored in briefRules (all but the citation check).
SWITCHABLE_KEYS = frozenset(rule.key for rule in BRIEF_RULES if rule.setting is None)


@dataclass(frozen=True)
class BriefRules:
    """The rules switched off for one Brief request."""

    off: frozenset[str] = field(default_factory=frozenset)

    def on(self, key: str) -> bool:
        return key not in self.off

    @classmethod
    def from_settings(cls, settings: dict | None) -> "BriefRules":
        """One group's stored choices, as a Brief experiment applies them."""
        stored = (settings or {}).get(BRIEF_RULES_KEY) or {}
        return cls(frozenset(key for key, value in stored.items() if value is False))


ALL_ON = BriefRules()
_ACTIVE: ContextVar[BriefRules] = ContextVar("brief_rules", default=ALL_ON)


def brief_rule_on(key: str) -> bool:
    """Whether a rule applies to the Brief section being written now."""
    return _ACTIVE.get().on(key)


@contextmanager
def applying_brief_rules(rules: BriefRules) -> Iterator[None]:
    """Make ``rules`` the active rules while a Brief section is written."""
    token = _ACTIVE.set(rules)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def brief_rules_for_groups(groups: Sequence) -> BriefRules:
    """Each rule's value from the first group that set it, in the usual group
    order (as the Brief tab's other settings); a rule no group set is on."""
    off = set()
    for key in SWITCHABLE_KEYS:
        for group in groups:
            value = ((group.search_settings or {}).get(BRIEF_RULES_KEY) or {}).get(key)
            if value is not None:
                if value is False:
                    off.add(key)
                break
    return BriefRules(frozenset(off))


def validate_brief_rules(settings: dict) -> None:
    """Refuse a saved rule set with an unknown rule or a value that is not true
    or false."""
    if BRIEF_RULES_KEY not in settings:
        return
    stored = settings[BRIEF_RULES_KEY]
    if not isinstance(stored, dict):
        raise HTTPException(
            status_code=422, detail="Brief writing rules must be a list of switches."
        )
    unknown = sorted(key for key in stored if key not in SWITCHABLE_KEYS)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown Brief writing rules: {', '.join(unknown)}.",
        )
    if any(not isinstance(value, bool) for value in stored.values()):
        raise HTTPException(
            status_code=422,
            detail="Each Brief writing rule must be switched on or off.",
        )
    if not stored:
        del settings[BRIEF_RULES_KEY]


def brief_rules_listing() -> list[dict]:
    """The rules in the order Group Settings shows them."""
    return [
        {
            "key": rule.key,
            "group": rule.group,
            "name": rule.name,
            "whenOn": rule.when_on,
            "whenOff": rule.when_off,
            "needs": rule.needs,
            "setting": rule.setting,
        }
        for rule in BRIEF_RULES
    ]

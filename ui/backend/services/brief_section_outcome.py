"""Why a Brief section ended with no text.

A section can finish its research and still have nothing to show: the search
found no passages, none of the passages fit the section's instructions, or no
sentence of the draft passed the Brief's checks. The writer counts what it did
in a ``SectionWriting``, so the log and the page can say which of these
happened instead of only that the section was not written.
"""

from dataclasses import dataclass, field


def _passages(count: int) -> str:
    return "1 passage" if count == 1 else f"{count} passages"


@dataclass
class SectionWriting:
    """What the writer did for one Brief section, counted as it goes.

    ``offered`` and ``picked`` hold passage labels, so a passage given to
    several writing passes counts once.
    """

    # Passages the search found and the writer was given.
    offered: set[int] = field(default_factory=set)
    # Passages the writer kept after checking them against the instructions.
    picked: set[int] = field(default_factory=set)
    # Drafts the writing model returned.
    drafts: int = 0

    def unwritten_reason(self) -> str:
        """One sentence for the page: the step that left the section empty."""
        if not self.offered:
            return (
                "Nothing was written: the search found no passages for this "
                "section. Check the brief's sources and search settings."
            )
        found = _passages(len(self.offered))
        if not self.picked:
            return (
                f"Nothing was written: the search found {found}, and none fit "
                "this section's instructions. Check that the section's guidance "
                "matches the brief's topic and sources."
            )
        return (
            f"Nothing was written: the search found {found} and the writer used "
            f"{len(self.picked)}, but no sentence of its draft passed the "
            "Brief's checks."
        )

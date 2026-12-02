"""Resolve a saved evaluation draft's inline markers against its own source snapshot."""

import re

from ui.backend.services.brief_citation_model import (
    CITATION_RE,
    UNRESOLVED_RE,
    parse_marker_numbers,
)
from ui.backend.services.citation_fidelity import (
    match_key,
    split_sentences,
    strip_citation_markers,
)

_MARKER = re.compile(f"{CITATION_RE.pattern}|{UNRESOLVED_RE.pattern}")


def _claim(sentence, positions, references, reference_indices):
    parts = []
    cited = []
    start = 0
    for match in _MARKER.finditer(sentence):
        if match.start() > start:
            parts.append({"text": sentence[start : match.start()]})
        parts.append({"text": match.group(), "marker": True})
        labels = (
            [str(n) for n in parse_marker_numbers(match[1])]
            if match[1]
            else [f"?{match[2]}"]
        )
        for label in labels:
            if label not in reference_indices:
                reference_indices[label] = len(references)
                references.append(
                    {"label": label, "source_position": positions.get(label)}
                )
            cited.append(reference_indices[label])
        start = match.end()
    if start < len(sentence):
        parts.append({"text": sentence[start:]})
    return {"parts": parts, "references": list(dict.fromkeys(cited))}


def brief_claim_evidence(output):
    if not output or output.get("capability") != "brief":
        return None
    if output.get("written") is False or not (output.get("summary") or "").strip():
        return None
    positions = {
        str(source["index"]): offset
        for offset, source in enumerate(output.get("sources") or [])
        if source.get("index") is not None
    }
    references: list[dict] = []
    indices: dict[str, int] = {}
    paragraphs = [
        [
            _claim(sentence, positions, references, indices)
            for sentence in split_sentences(block)
        ]
        for block in re.split(r"\n\s*\n", output["summary"].strip())
    ]
    return {"paragraphs": paragraphs, "references": references}


def is_factual_criterion(assertion):
    return assertion.get("type") == "brief_factual" or (
        assertion.get("type") == "llm_judge"
        and str(assertion.get("rubric", ""))
        .strip()
        .startswith("Check factual grounding against the cited excerpts.")
    )


def factual_verdict(score, missing_source=False):
    if missing_source or score is None:
        return "cannot_assess"
    if score == 1:
        return "supported"
    return "partially_supported" if score > 0 else "unsupported"


def unsupported_citation_grade(number, labels):
    numbers = ", ".join(label.lstrip("?") for label in labels)
    reason = (
        f"The claim cites {numbers}, which has no matching source."
        if len(labels) == 1
        else f"The claim cites {numbers}. None of these numbers matches a source."
    )
    unmatched = all(label.startswith("?") for label in labels)
    if not unmatched:
        reason = (
            f"The brief contains no source excerpt for the cited evidence ({numbers})."
        )
    return dict(
        claim=number,
        factual=True,
        score=0.0,
        passed=False,
        evidence_failed=True,
        verdict="unsupported",
        outcome="unmatched_citation" if unmatched else "missing_excerpt",
        reason=reason,
        supporting_quotes=[],
        unmet=[reason],
    )


def _claim_verdict(grade, refs):
    # Older runs stored unresolved numbers as missing-excerpt errors.
    if grade.get("outcome") == "missing_source" and refs:
        return {
            **grade,
            **unsupported_citation_grade(
                grade["claim"], [ref["label"] for ref in refs]
            ),
            "error": False,
        }
    if "verdict" in grade:
        return grade
    unavailable = bool(refs) and all(ref["source_position"] is None for ref in refs)
    return {**grade, "verdict": factual_verdict(grade.get("score"), unavailable)}


def with_claim_verdicts(assessment, evidence):
    grades = assessment.get("claim_grades")
    if not grades or not evidence:
        return assessment
    references = evidence["references"]
    refs_by_claim = [
        [references[i] for i in claim["references"]]
        for paragraph in evidence["paragraphs"]
        for claim in paragraph
    ]
    return {
        **assessment,
        "claim_grades": [
            _claim_verdict(grade, refs_by_claim[grade["claim"] - 1]) for grade in grades
        ],
    }


def link_assessment_claims(assertions, evidence):
    """Identify literal quotations of the saved draft, without inferring a judge's intent."""
    claims = [
        match_key(strip_citation_markers("".join(p["text"] for p in claim["parts"])))
        for paragraph in evidence["paragraphs"]
        for claim in paragraph
    ]
    linked = []
    for assertion in assertions:
        reason = assertion.get("message") or ""
        quoted = [
            match_key(strip_citation_markers(phrase))
            for groups in re.findall(
                r"""“([^”]+)”|‘([^’]+)’|"([^"]+)"|(?<!\w)'(.+?)'(?!\w)""", reason
            )
            for phrase in groups
            if phrase
        ]
        mentioned = [
            i
            for i, claim in enumerate(claims)
            if any(phrase and f" {phrase} " in f" {claim} " for phrase in quoted)
        ]
        result = {**assertion, "quoted_claims": mentioned}
        if is_factual_criterion(assertion):
            result = with_claim_verdicts(result, evidence)
            result["factual_support"] = True
        linked.append(result)
    return linked

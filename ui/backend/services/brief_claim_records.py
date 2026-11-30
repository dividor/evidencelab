"""Project the factual grades of a pinned Brief into document and export views."""

from types import SimpleNamespace
from uuid import uuid5

from ui.backend.services.brief_experiment_claims import with_claim_verdicts
from ui.backend.services.citation_fidelity import CitedPassage, verify_quotes

SOURCE_FIELDS = (
    "index",
    "title",
    "page",
    "headings",
    "text",
    "sourceId",
    "chunkId",
    "docId",
    "pdfUrl",
    "reportUrl",
    "agentIndices",
    "runId",
)


def uses_claim_records(check):
    return bool(
        (getattr(check, "summary_stats", None) or {}).get("claim_record_version") == 1
    )


def _claims(section):
    evidence = section["brief_evidence"]
    return [c for p in evidence["paragraphs"] for c in p] if evidence else []


def _factual(section):
    return next(a for a in section["assertion_results"] if a["type"] == "brief_factual")


def bind_claims(section, version_id, offset):
    """Give each grade and its evidence the same immutable identity before saving."""
    claims = _claims(section)
    if not claims:
        return
    check = _factual(section)
    grades = {g["claim"]: g for g in check.get("claim_grades", [])}
    if not grades and check.get("error"):
        grades = {
            n: dict(
                claim=n,
                error=True,
                outcome="grading_error",
                verdict="cannot_assess",
                reason=check["message"],
            )
            for n in range(1, len(claims) + 1)
        }
    if len(check.get("claim_grades") or grades) != len(grades) or set(grades) != set(
        range(1, len(claims) + 1)
    ):
        raise ValueError("Factual grades do not match the pinned section's claims.")
    for n, claim in enumerate(claims, 1):
        key = str(uuid5(version_id, f"{section['section_id']}/{n}"))
        claim["claim_id"] = key
        grades[n].update(claim_id=key, passage_id=offset + n)
    check["claim_grades"] = [grades[n] for n in sorted(grades)]


def _passage(section, claim):
    sources = section["actual_output"]["sources"]
    references = section["brief_evidence"]["references"]
    passage = CitedPassage(
        section["heading"], "".join(p["text"] for p in claim["parts"]), []
    )
    for index in claim["references"]:
        ref = references[index]
        number = int(ref["label"].lstrip("?"))
        if not ref["label"].startswith("?"):
            passage.citation_indices.append(number)
        if ref["source_position"] is None:
            passage.missing_indices.append(number)
        else:
            passage.sources.append(sources[ref["source_position"]])
    return passage


def attach_quote_checks(section):
    """Store each graded claim's quote results with its grade, once.

    Locating the judge's quotes in the excerpts is a fuzzy match: about 17 s
    of CPU for a 213-claim check. A grade's quotes never change, so they are
    checked when the section is graded and stored as ``quote_checks``; reading
    a check uses the stored results. Returns whether anything was added.
    """
    claims = {c["claim_id"]: c for c in _claims(section)}
    factual = _factual(section)
    # The quotes a reader is shown: an older grade is resolved before display.
    shown = with_claim_verdicts(factual, section["brief_evidence"])
    changed = False
    for grade, resolved in zip(
        factual.get("claim_grades", []), shown.get("claim_grades", [])
    ):
        if "quote_checks" in grade:
            continue
        passage = _passage(section, claims[grade["claim_id"]])
        grade["quote_checks"] = verify_quotes(
            passage, resolved.get("supporting_quotes", [])
        )
        changed = True
    return changed


def ensure_quote_checks(sections):
    """Add any missing quote results (checks saved before they were stored)."""
    return any([attach_quote_checks(section) for section in sections])


def _stored_quote_checks(grade):
    if "quote_checks" not in grade:
        raise ValueError(
            "A claim grade has no stored quote checks: call ensure_quote_checks "
            "on the check's sections first."
        )
    checks = grade["quote_checks"]
    if len(checks) != len(grade.get("supporting_quotes", [])):
        raise ValueError("A claim grade's stored quote checks do not match its quotes.")
    return checks


def claim_passages(sections, passage_id=None):
    """Resolve by saved claim ID. Never match a judgement by list order or prose.

    Uses each grade's stored quote results (see attach_quote_checks), so
    reading a check never runs the fuzzy quote match.
    """
    from ui.backend.services.citation_check_runner import passage_record

    for section in sections:
        claims = {c["claim_id"]: c for c in _claims(section)}
        assessment = with_claim_verdicts(_factual(section), section["brief_evidence"])
        for grade in assessment.get("claim_grades", []):
            pid = grade["passage_id"]
            if passage_id is not None and pid != passage_id:
                continue
            claim = claims[grade["claim_id"]]
            passage = _passage(section, claim)
            decision = dict(
                verdict=grade["verdict"],
                explanation=grade["reason"],
                problems=grade.get("unmet", []),
                confidence=None,
                supporting_quotes=grade.get("supporting_quotes", []),
            )
            row = passage_record(
                pid,
                passage,
                decision,
                error=grade["reason"] if grade.get("error") else None,
                quote_checks=_stored_quote_checks(grade),
            )
            row.update(
                id=grade["claim_id"],
                score=grade.get("score"),
                passed=grade.get("passed"),
                # The grade as the judge gave it; the stored quote results are
                # already in the row's supporting quotes.
                grade={k: v for k, v in grade.items() if k != "quote_checks"},
                section_id=section["section_id"],
                claim_number=grade["claim"],
                claim_text=passage.passage,
                outcome=grade.get(
                    "outcome", "grading_error" if grade.get("error") else "assessed"
                ),
            )
            yield section["section_id"], passage, row


def check_rows(check):
    if uses_claim_records(check):
        return [row for _, _, row in claim_passages(check.section_results)]
    from ui.backend.schemas.testing import BriefCitationCheckPassageRead

    return [
        BriefCitationCheckPassageRead.model_validate(p).model_dump()
        for p in check.passages
    ]


def checked_pairs(check):
    return [
        (sid, p, SimpleNamespace(**row))
        for sid, p, row in claim_passages(check.section_results)
    ]

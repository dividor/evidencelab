"""Unit tests for the brief citation mapping and renumbering service."""

import copy
import json
import time

import pytest

from ui.backend.services import brief_citations as bc

pytestmark = pytest.mark.unit


def src(index, chunk, doc="d1", page=None, text=None, title=None):
    """An agent source record as the deep-research stream emits it."""
    return {
        "chunkId": chunk,
        "docId": doc,
        "title": title or f"Doc {doc}",
        "text": text or f"Excerpt of {chunk}",
        "score": 0.5,
        "page": page,
        "index": index,
        "headings": [],
    }


def empty_brief(*section_ids):
    return {
        "citationsVersion": 2,
        "title": "Brief",
        "referenceGrouping": "passage",
        "sources": [],
        "sections": [
            {"id": sid, "title": f"Section {sid}", "level": 1, "status": "pending"}
            for sid in section_ids
        ],
    }


def run(content, sources, mode="generate", **extra):
    return {"mode": mode, "content": content, "sources": sources, **extra}


def display_content(brief, section_id):
    return bc.find_section(brief, section_id)["renumbered"]["content"]


def references(brief):
    return [(r["n"], r["sourceId"], r["page"]) for r in brief["references"]]


# ---------------------------------------------------------------------------
# The "Include excerpt with reference" setting
# ---------------------------------------------------------------------------


class TestReferenceExcerptsSetting:
    def test_save_when_on_then_stored(self):
        brief = bc.apply_structure(empty_brief("a"), {"referenceExcerpts": True})
        assert brief["referenceExcerpts"] is True
        assert bc.expand_for_read(brief)["referenceExcerpts"] is True

    def test_save_when_turned_off_then_removed(self):
        brief = bc.apply_structure(empty_brief("a"), {"referenceExcerpts": True})
        bc.apply_structure(brief, {"referenceExcerpts": False})
        assert "referenceExcerpts" not in brief

    def test_save_when_left_out_then_kept(self):
        brief = bc.apply_structure(empty_brief("a"), {"referenceExcerpts": True})
        bc.apply_structure(brief, {"title": "Renamed"})
        assert brief["referenceExcerpts"] is True

    def test_save_when_not_true_or_false_then_refused(self):
        with pytest.raises(bc.BriefCitationError):
            bc.apply_structure(empty_brief("a"), {"referenceExcerpts": "yes"})


# ---------------------------------------------------------------------------
# Originals
# ---------------------------------------------------------------------------


class TestOriginal:
    def test_original_stored_unchanged_and_survives_later_changes(self):
        brief = empty_brief("a", "b")
        sources = [src(1, "c1", page=4), src(2, "c2", page=9)]
        text = "# Section a\n\nA claim [2]. Another [1]."
        bc.record_run(brief, "a", run(text, sources), now_ms=1)
        original = copy.deepcopy(bc.find_section(brief, "a")["runs"][0])
        assert original["content"] == text
        assert original["sources"] == sources

        bc.record_run(brief, "b", run("B cites [1].", [src(1, "c2")]), now_ms=2)
        bc.set_grouping(brief, "document-single", now_ms=3)
        bc.apply_structure(
            brief,
            {"sections": [{"id": "b", "title": "B first"}, {"id": "a", "title": "A"}]},
            now_ms=4,
        )
        bc.set_highlights(brief, {"s1": [{"claim": "x", "matches": []}]})
        assert bc.find_section(brief, "a")["runs"][0] == original
        # The display text was derived; the original kept its own numbers.
        assert "[2]" in original["content"]
        assert display_content(brief, "a").startswith("A claim [")

    def test_run_summary_omits_content_and_sources(self):
        brief = empty_brief("a")
        bc.record_run(
            brief, "a", run("Text [1].", [src(1, "c1")], runId="abc"), now_ms=1
        )
        read = bc.expand_for_read(brief)
        summary = read["sections"][0]["runs"][0]
        assert "content" not in summary and "sources" not in summary
        assert summary["runId"] == "abc"
        assert summary["sourceCount"] == 1 and summary["citedCount"] == 1
        assert summary["mapping"] == {"1": "s1"}
        assert "sources" not in read  # the brief-wide list is not returned

    def test_run_detail_returns_the_original_and_display_numbers(self):
        brief = empty_brief("a", "b")
        bc.record_run(brief, "a", run("A [1].", [src(1, "c1")]), now_ms=1)
        bc.record_run(
            brief, "b", run("B [1] and [2].", [src(1, "c2"), src(2, "c1")]), now_ms=2
        )
        detail = bc.run_detail(brief, "b", "r2")
        assert detail["content"] == "B [1] and [2]."
        assert detail["displayNumbers"] == {"1": 2, "2": 1}

    def test_legacy_content_is_refused(self):
        legacy = {"sections": [{"content": "x [1]", "sources": [src(1, "c1")]}]}
        with pytest.raises(bc.LegacyBriefError):
            bc.renumber(legacy)
        with pytest.raises(bc.LegacyBriefError):
            bc.record_run(legacy, "a", run("x", []))


# ---------------------------------------------------------------------------
# Numbering
# ---------------------------------------------------------------------------


class TestNumbering:
    def test_same_chunk_cited_from_two_sections_gets_one_number(self):
        brief = empty_brief("a", "b")
        bc.record_run(
            brief, "a", run("First [1]. Second [2].", [src(1, "c1"), src(2, "c2")])
        )
        bc.record_run(
            brief, "b", run("Again [1]. New [2].", [src(1, "c1"), src(2, "c3")])
        )
        assert display_content(brief, "a") == "First [1]. Second [2]."
        assert display_content(brief, "b") == "Again [1]. New [3]."
        assert references(brief) == [(1, "s1", None), (2, "s2", None), (3, "s3", None)]
        assert len(brief["sources"]) == 3

    def test_same_agent_number_in_two_sections_means_two_numbers(self):
        brief = empty_brief("a", "b")
        bc.record_run(brief, "a", run("A [1].", [src(1, "c1")]))
        bc.record_run(brief, "b", run("B [1].", [src(1, "c2")]))
        assert display_content(brief, "b") == "B [2]."
        assert [r["sourceId"] for r in brief["references"]] == ["s1", "s2"]

    def test_numbers_follow_reading_order_not_agent_order(self):
        brief = empty_brief("a")
        bc.record_run(
            brief, "a", run("Late [3]. Early [1].", [src(1, "c1"), src(3, "c3")])
        )
        assert display_content(brief, "a") == "Late [1]. Early [2]."

    def test_combined_marker_is_rewritten_and_deduplicated(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("Claim [2, 1, 2].", [src(1, "c1"), src(2, "c2")]))
        assert display_content(brief, "a") == "Claim [1, 2]."

    def test_section_order_renumbers_and_a_save_cannot_hide_a_researched_section(self):
        brief = empty_brief("a", "b")
        bc.record_run(brief, "a", run("A [1].", [src(1, "c1")]))
        bc.record_run(brief, "b", run("B [1].", [src(1, "c2")]))
        # The client's snapshot says "a" is pending (a save racing a research
        # run, or a regenerate in progress): the stored run keeps it done.
        bc.apply_structure(
            brief, {"sections": [{"id": "b"}, {"id": "a", "status": "pending"}]}
        )
        assert display_content(brief, "b") == "B [1]."
        assert display_content(brief, "a") == "A [2]."
        assert bc.find_section(brief, "a")["status"] == "done"
        assert references(brief) == [(1, "s2", None), (2, "s1", None)]
        # And a section with no run is pending whatever the client says.
        bc.apply_structure(
            brief,
            {"sections": [{"id": "a"}, {"id": "c", "title": "C", "status": "done"}]},
        )
        assert bc.find_section(brief, "c")["status"] == "pending"
        assert references(brief) == [(1, "s1", None)]

    def test_leading_title_stripped_and_adjacent_duplicates_collapsed(self):
        brief = empty_brief("a")
        bc.find_section(brief, "a")["title"] = "Findings"
        bc.record_run(
            brief,
            "a",
            run("## Findings\n\nOne [1][1]. Two [1] [1].", [src(1, "c1")]),
        )
        assert display_content(brief, "a") == "One [1]. Two [1]."

    def test_renaming_an_older_section_keeps_its_original_title_out_of_the_body(self):
        brief = empty_brief("a")
        section = bc.find_section(brief, "a")
        bc.record_run(
            brief,
            "a",
            run(
                "## Section a\n\n### Methods\n\nWe counted visits [1].", [src(1, "c1")]
            ),
        )
        del section["runs"][0]["sectionTitle"]
        bc.apply_structure(brief, {"sections": [{"id": "a", "title": "Clinic visits"}]})
        assert display_content(brief, "a") == "### Methods\n\nWe counted visits [1]."

    def test_saving_preserves_the_first_subheading_of_the_section_body(self):
        brief = empty_brief("a")
        bc.find_section(brief, "a")["title"] = "Training in schools"
        body = "### Who participated\n\nTeachers led the lessons [1]."
        bc.record_run(brief, "a", run(body, [src(1, "c1")]))
        assert display_content(brief, "a") == body

    def test_source_count_is_every_registered_record(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("Only [1].", [src(1, "c1"), src(2, "c2")]))
        assert brief["sourceCount"] == 2
        assert (
            bc.expand_for_read(brief)["sections"][0]["renumbered"]["sources"][0][
                "chunkId"
            ]
            == "c1"
        )


class TestUnresolvedAndRejected:
    def test_unresolved_marker_is_recorded_and_kept_visible(self):
        brief = empty_brief("a")
        bc.record_run(
            brief, "a", run("Fine [1]. Lost [7]. Mixed [1, 7].", [src(1, "c1")])
        )
        section = bc.find_section(brief, "a")
        assert section["runs"][0]["unresolved"] == [{"n": 7, "reason": "no-source"}]
        assert section["renumbered"]["unresolved"] == [{"n": 7, "reason": "no-source"}]
        assert section["audit"][0]["unresolvedCount"] == 1
        assert display_content(brief, "a") == "Fine [1]. Lost [?7]. Mixed [1][?7]."
        assert bc.CITATION_RE.search("[?7]") is None

    def test_source_without_chunk_id_is_rejected_not_merged(self):
        brief = empty_brief("a")
        no_chunk = {**src(2, "", doc="d9", page=3), "chunkId": ""}
        bc.record_run(brief, "a", run("Ok [1]. Bad [2].", [src(1, "c1"), no_chunk]))
        section = bc.find_section(brief, "a")
        assert [s["chunkId"] for s in brief["sources"]] == ["c1"]
        assert section["runs"][0]["rejected"] == [{"index": 2, "reason": "no-chunk-id"}]
        assert section["runs"][0]["unresolved"] == [{"n": 2, "reason": "no-chunk-id"}]
        assert display_content(brief, "a") == "Ok [1]. Bad [?2]."
        assert not any(s.get("page") == 3 for s in brief["sources"])

    def test_unresolved_markers_appear_in_display_sections(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("Lost [7].", []))
        sections = bc.display_sections(brief)
        assert sections[0]["content"] == "Lost [?7]."
        assert sections[0]["unresolved"] == [{"n": 7, "reason": "no-source"}]


# ---------------------------------------------------------------------------
# Grouping
# ---------------------------------------------------------------------------


class TestGrouping:
    def _two_pages(self):
        brief = empty_brief("a", "b")
        bc.record_run(
            brief,
            "a",
            run(
                "P32 [1]. P56 [2]. Other [3].",
                [
                    src(1, "c1", page=32),
                    src(2, "c2", page=56),
                    src(3, "c3", doc="d2", page=4),
                ],
            ),
        )
        bc.record_run(brief, "b", run("Back to p56 [1].", [src(1, "c2", page=56)]))
        return brief

    def test_per_passage_numbers_each_chunk_with_its_page(self):
        brief = self._two_pages()
        assert display_content(brief, "a") == "P32 [1]. P56 [2]. Other [3]."
        assert display_content(brief, "b") == "Back to p56 [2]."
        assert references(brief) == [(1, "s1", 32), (2, "s2", 56), (3, "s3", 4)]
        assert [g["title"] for g in brief["referenceGroups"]] == ["Doc d1", "Doc d2"]
        assert [c["n"] for c in brief["referenceGroups"][0]["cites"]] == [1, 2]

    def test_per_document_single_shares_one_number_without_pages(self):
        brief = self._two_pages()
        bc.set_grouping(brief, "document-single")
        assert display_content(brief, "a") == "P32 [1]. P56 [1]. Other [2]."
        assert display_content(brief, "b") == "Back to p56 [1]."
        assert references(brief) == [(1, "s1", None), (2, "s3", None)]
        row = bc.find_section(brief, "a")["renumbered"]["sources"][0]
        assert row == {"index": 1, "sourceId": "s1", "variantIds": ["s2"]}
        expanded = bc.expand_for_read(brief)["sections"][0]["renumbered"]["sources"][0]
        assert [v["chunkId"] for v in expanded["variants"]] == ["c2"]

    def test_read_when_per_passage_then_each_reference_has_its_one_passage(self):
        read = bc.expand_for_read(self._two_pages())
        assert [(r["n"], r["passages"]) for r in read["references"]] == [
            (1, [{"sourceId": "s1", "page": 32}]),
            (2, [{"sourceId": "s2", "page": 56}]),
            (3, [{"sourceId": "s3", "page": 4}]),
        ]

    def test_read_when_per_document_single_then_reference_lists_every_passage(self):
        brief = self._two_pages()
        bc.set_grouping(brief, "document-single")
        read = bc.expand_for_read(brief)
        assert [(r["n"], r["passages"]) for r in read["references"]] == [
            (1, [{"sourceId": "s1", "page": 32}, {"sourceId": "s2", "page": 56}]),
            (2, [{"sourceId": "s3", "page": 4}]),
        ]

    def test_read_when_section_removed_then_its_passages_are_left_out(self):
        brief = self._two_pages()
        bc.set_grouping(brief, "document-single")
        bc.apply_structure(brief, {"sections": [{"id": "b", "title": "B"}]})
        read = bc.expand_for_read(brief)
        assert [(r["n"], r["passages"]) for r in read["references"]] == [
            (1, [{"sourceId": "s2", "page": 56}]),
        ]

    def test_grouping_change_rewrites_stored_renumbered_version(self):
        brief = self._two_pages()
        before = copy.deepcopy(bc.find_section(brief, "a")["renumbered"])
        bc.set_grouping(brief, "document-single", now_ms=99)
        after = bc.find_section(brief, "a")["renumbered"]
        assert after["grouping"] == "document-single"
        assert after["computedAt"] == 99
        assert after["content"] != before["content"]
        bc.set_grouping(brief, "passage")
        assert bc.find_section(brief, "a")["renumbered"]["content"] == before["content"]

    def test_document_multiple_numbers_like_passage(self):
        brief = self._two_pages()
        passage = display_content(brief, "a")
        bc.set_grouping(brief, "document-multiple")
        assert display_content(brief, "a") == passage

    def test_unknown_grouping_rejected(self):
        with pytest.raises(bc.BriefCitationError):
            bc.set_grouping(empty_brief("a"), "by-colour")


# ---------------------------------------------------------------------------
# Stability of ids across regenerate / reorder / delete
# ---------------------------------------------------------------------------


class TestStability:
    def _brief(self):
        brief = empty_brief("a", "b", "c")
        bc.record_run(brief, "a", run("A [1].", [src(1, "c1")]))
        bc.record_run(brief, "b", run("B [1] [2].", [src(1, "c2"), src(2, "c1")]))
        bc.record_run(brief, "c", run("C [1].", [src(1, "c3")]))
        return brief

    def test_regenerating_one_section_keeps_other_ids(self):
        brief = self._brief()
        bc.record_run(brief, "a", run("A again [1] [2].", [src(1, "c9"), src(2, "c1")]))
        ids = {s["chunkId"]: s["id"] for s in brief["sources"]}
        assert ids["c1"] == "s1" and ids["c2"] == "s2" and ids["c3"] == "s3"
        assert ids["c9"] == "s4"
        # b still cites s2 and s1; c still cites s3.
        b_rows = bc.find_section(brief, "b")["renumbered"]["sources"]
        assert [r["sourceId"] for r in b_rows] == ["s2", "s1"]

    def test_reordering_changes_numbers_but_not_ids(self):
        brief = self._brief()
        bc.apply_structure(brief, {"sections": [{"id": "c"}, {"id": "b"}, {"id": "a"}]})
        assert display_content(brief, "c") == "C [1]."
        assert display_content(brief, "b") == "B [2] [3]."
        assert display_content(brief, "a") == "A [3]."
        assert [r["sourceId"] for r in brief["references"]] == ["s3", "s2", "s1"]

    def test_deleting_a_section_drops_its_runs_but_keeps_source_ids(self):
        brief = self._brief()
        bc.apply_structure(brief, {"sections": [{"id": "a"}, {"id": "c"}]})
        assert [s["id"] for s in brief["sections"]] == ["a", "c"]
        assert {s["id"] for s in brief["sources"]} == {"s1", "s2", "s3"}
        assert references(brief) == [(1, "s1", None), (2, "s3", None)]

    def test_new_section_with_template_text_gets_a_manual_run(self):
        brief = empty_brief()
        bc.apply_structure(
            brief,
            {
                "sections": [
                    {
                        "id": "t",
                        "title": "T",
                        "status": "done",
                        "content": "Given text.",
                    }
                ]
            },
        )
        section = bc.find_section(brief, "t")
        assert section["runs"][0]["mode"] == "manual"
        assert section["renumbered"]["content"] == "Given text."

    def test_structure_save_cannot_alter_citation_facts(self):
        brief = self._brief()
        tampered = {
            "sections": [{"id": "a", "renumbered": {"content": "hacked"}, "runs": []}],
            "sources": [],
            "references": [{"n": 9}],
        }
        bc.apply_structure(brief, tampered)
        assert display_content(brief, "a") == "A [1]."
        assert len(brief["sources"]) == 3
        assert bc.find_section(brief, "a")["runs"]


# ---------------------------------------------------------------------------
# Revise, reject, retention
# ---------------------------------------------------------------------------


class TestRunsAndRetention:
    def test_record_run_when_rules_off_and_sources_given_then_run_keeps_both(self):
        brief = empty_brief("a")
        labels = ["Country: Benin", "Year Published: 2022–2026"]
        bc.record_run(
            brief,
            "a",
            run(
                "Draft [1].",
                [src(1, "c1")],
                rulesOff=["cutToTarget"],
                sourceFilters=labels,
            ),
            now_ms=1,
        )
        stored = bc.find_section(brief, "a")["runs"][0]
        assert stored["rulesOff"] == ["cutToTarget"]
        assert stored["sourceFilters"] == labels

    def test_record_run_without_rules_or_sources_then_run_has_neither(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("Draft [1].", [src(1, "c1")]), now_ms=1)
        stored = bc.find_section(brief, "a")["runs"][0]
        assert "rulesOff" not in stored
        assert "sourceFilters" not in stored

    def test_edit_inherits_sources_and_records_before_after(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("Draft [1].", [src(1, "c1")]), now_ms=1)
        bc.record_run(
            brief,
            "a",
            {"mode": "edit", "content": "Polished [1].", "instruction": "polish"},
            now_ms=2,
        )
        section = bc.find_section(brief, "a")
        # The edit was written against the display numbering, so its sources
        # are the display records numbered as shown; the superseded run is
        # trimmed to its cited records straight away.
        assert [(s["index"], s["chunkId"]) for s in section["runs"][1]["sources"]] == [
            (1, "c1")
        ]
        assert section["runs"][1]["sourcesRetained"] == "exact"
        assert section["runs"][0]["status"] == "superseded"
        assert section["runs"][0]["sourcesRetained"] == "cited-without-excerpt"
        entry = section["audit"][1]
        assert entry["kind"] == "edit" and entry["runId"] == "r2"
        assert (entry["before"], entry["after"]) == ("Draft [1].", "Polished [1].")
        assert display_content(brief, "a") == "Polished [1]."

    def test_revise_run_uses_display_numbering_and_based_on_guard(self):
        brief = empty_brief("a", "b")
        bc.record_run(brief, "a", run("A [1].", [src(1, "c1")]))
        bc.record_run(brief, "b", run("B [4] then [2].", [src(2, "c1"), src(4, "c9")]))
        # On screen section b reads "B [2] then [1]."; a manual edit of that
        # text keeps [2] pointing at c9 and [1] at c1.
        assert bc.display_numbering(bc.find_section(brief, "b")) == {
            "1": "s1",
            "2": "s2",
        }
        bc.record_run(
            brief,
            "b",
            {
                "mode": "manual",
                "content": "B [2] edited, then [1].",
                "basedOn": {"1": "s1", "2": "s2"},
            },
        )
        section = bc.find_section(brief, "b")
        assert [(s["index"], s["chunkId"]) for s in section["runs"][1]["sources"]] == [
            (2, "c9"),
            (1, "c1"),
        ]
        assert display_content(brief, "b") == "B [2] edited, then [1]."
        assert [r["sourceId"] for r in brief["references"]] == ["s1", "s2"]
        with pytest.raises(bc.BriefCitationError):
            bc.record_run(
                brief, "b", {"mode": "manual", "content": "x", "basedOn": {"1": "s2"}}
            )

    def test_reject_restores_previous_run_and_marks_its_audit_row(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("Draft [1].", [src(1, "c1")]))
        bc.record_run(
            brief,
            "a",
            {
                "mode": "update",
                "content": "Updated [1] [2].",
                "sources": [src(1, "c1"), src(2, "c2")],
                "review": True,
            },
        )
        bc.reject_run(brief, "a", "r2")
        section = bc.find_section(brief, "a")
        assert section["currentRunId"] == "r1"
        assert section["runs"][1]["status"] == "rejected"
        # The rejected change keeps its Log row, marked rejected.
        assert [(a["runId"], a.get("status")) for a in section["audit"]] == [
            ("r1", None),
            ("r2", "rejected"),
        ]
        assert "pendingReview" not in section
        assert display_content(brief, "a") == "Draft [1]."
        with pytest.raises(bc.BriefCitationError):
            bc.reject_run(brief, "a", "r2")

    def test_reject_refused_when_no_change_awaits_review(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("Draft [1].", [src(1, "c1")], review=True))
        # A section's first text has nothing to go back to: no review.
        assert "pendingReview" not in bc.find_section(brief, "a")
        with pytest.raises(bc.BriefCitationError):
            bc.reject_run(brief, "a", "r1")

    def test_retention_keeps_latest_exact_trims_four_drops_rest(self):
        brief = empty_brief("a")
        for i in range(1, 8):
            bc.record_run(
                brief,
                "a",
                run(
                    f"Run {i} cites [1].",
                    [src(1, f"c{i}", text="long excerpt"), src(2, "uncited")],
                ),
            )
        section = bc.find_section(brief, "a")
        assert [r["id"] for r in section["runs"]] == ["r3", "r4", "r5", "r6", "r7"]
        latest = section["runs"][-1]
        assert latest["sourcesRetained"] == "exact" and len(latest["sources"]) == 2
        older = section["runs"][0]
        assert older["sourcesRetained"] == "cited-without-excerpt"
        assert [s["chunkId"] for s in older["sources"]] == ["c3"]
        assert "text" not in older["sources"][0]
        assert older["content"] == "Run 3 cites [1]."
        assert older["mapping"] == {"1": "s4", "2": "s2"}
        # Every audit row still names its run, retained or not.
        assert [a["runId"] for a in section["audit"]] == [f"r{i}" for i in range(1, 8)]
        with pytest.raises(bc.BriefCitationError):
            bc.run_detail(brief, "a", "r1")

    def test_size_ceiling_is_enforced(self, monkeypatch):
        from ui.backend.services import brief_citation_runs

        monkeypatch.setattr(brief_citation_runs, "MAX_CONTENT_CHARS", 500)
        brief = empty_brief("a")
        with pytest.raises(bc.BriefTooLargeError):
            bc.record_run(brief, "a", run("x [1]", [src(1, "c1", text="y" * 600)]))


# ---------------------------------------------------------------------------
# Trace and anonymous operations
# ---------------------------------------------------------------------------


class TestTrace:
    def test_displayed_number_traces_to_agent_marker_and_source(self):
        brief = empty_brief("a", "b")
        bc.record_run(brief, "a", run("A [1].", [src(1, "c1")]))
        bc.record_run(brief, "b", run("B [5] again [5].", [src(5, "c7", page=12)]))
        t = bc.trace(brief, "b", 2)
        assert t["sourceId"] == "s2" and t["chunkId"] == "c7" and t["page"] == 12
        assert t["agentIndices"] == [5] and t["runId"] == "r2"
        assert t["agentSources"][0]["index"] == 5
        expanded = bc.display_sections(brief)[1]["sources"][0]
        assert expanded["index"] == 2 and expanded["agentIndices"] == [5]
        with pytest.raises(bc.BriefCitationError):
            bc.trace(brief, "b", 9)

    def test_apply_op_mirrors_the_endpoints(self):
        brief = empty_brief("a")
        brief = bc.apply_op(
            brief,
            {"type": "run", "sectionId": "a", "run": run("A [1].", [src(1, "c1")])},
        )
        brief = bc.apply_op(brief, {"type": "grouping", "grouping": "document-single"})
        brief = bc.apply_op(
            brief,
            {
                "type": "highlights",
                "highlights": {"s1": [{"claim": "a", "matches": []}]},
            },
        )
        assert bc.apply_op(brief, {"type": "read"}) is brief
        assert brief["referenceGrouping"] == "document-single"
        assert brief["sources"][0]["claimMatches"] == [{"claim": "a", "matches": []}]
        with pytest.raises(bc.BriefCitationError):
            bc.apply_op(brief, {"type": "explode"})

    def test_read_model_is_json_serialisable(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("A [1].", [src(1, "c1")]))
        json.dumps(bc.expand_for_read(brief))


# ---------------------------------------------------------------------------
# Reference lists the agent appended despite the prompt
# ---------------------------------------------------------------------------


PROSE = "A claim [1]. Another claim [2]."


class TestAgentReferenceList:
    @pytest.mark.parametrize(
        "heading",
        [
            "References",
            "References:",
            "## References",
            "### Cited References",
            "**References:**",
            "**Cited References**",
            "Reference List",
            "List of References",
            "Sources",
            "Cited Sources",
            "Works Cited",
            "Bibliography",
            "Citations",
            "5. References",
            "REFERENCES",
        ],
    )
    def test_strip_trailing_reference_list_when_heading_variant_then_removed(
        self, heading
    ):
        text = f"{PROSE}\n\n{heading}\n[1] WFP. (2023). A.\n[2] WFP. (2023). B.\n"
        assert bc.strip_trailing_reference_list(text) == PROSE

    @pytest.mark.parametrize(
        "entries",
        [
            # The shape seen in briefs: one `[n]` entry per line, no blank lines.
            "[1] WFP. (2023). Strategic Plan.\n[2] WFP. (2023). Iraq Country Brief.",
            "[1, 2] WFP. (2023). Both.",
            "- [1] WFP (2023) A.\n- [2] WFP (2023) B.",
            "* [1] A.\n\n* [2] B.",
            "1. WFP A [1]\n2. WFP B [2]",
            "1) WFP A [1]\n2) WFP B [2]",
            "- WFP. (2023). A. [1]\n- WFP. (2023). B. [2]",
            "• WFP. (2023). A. [1]",
        ],
    )
    def test_strip_trailing_reference_list_when_entries_are_list_lines_then_removed(
        self, entries
    ):
        text = f"{PROSE}\n\n## References\n\n{entries}\n"
        assert bc.strip_trailing_reference_list(text) == PROSE

    def test_strip_trailing_reference_list_when_line_is_long_then_still_fast(self):
        # A bullet followed by a long run of spaces took time that grew with
        # the square of its length: 15 seconds for this line on the machine
        # that measured it, and a few milliseconds since.
        text = f"{PROSE}\n\n* {' ' * 200_000}x"
        started = time.perf_counter()
        assert bc.strip_trailing_reference_list(text) == text
        assert time.perf_counter() - started < 2

    def test_strip_trailing_reference_list_when_bullet_widely_spaced_then_removed(self):
        text = (
            f"{PROSE}\n\nSources\n*      WFP (2023), Annual report [1]\n-\tFAO [2, 3]"
        )
        assert bc.strip_trailing_reference_list(text) == PROSE

    def test_strip_trailing_reference_list_when_entries_inline_then_removed(self):
        text = f"{PROSE}\n\nReferences: [1] WFP. (2023). A. [2] WFP. (2023). B."
        assert bc.strip_trailing_reference_list(text) == PROSE

    def test_strip_trailing_reference_list_when_heading_alone_then_removed(self):
        assert bc.strip_trailing_reference_list(f"{PROSE}\n\nReferences\n") == PROSE

    @pytest.mark.parametrize(
        "text",
        [
            # Prose after the list: the block is not trailing.
            f"{PROSE}\n\n## References\n[1] A.\n\nMore prose follows [1].",
            # Prose under the heading, not a list.
            f"{PROSE}\n\n## Sources\nThe sources were mainly country briefs [2].",
            # A year and a period open a sentence, not a list entry.
            f"{PROSE}\n\n## Sources\n2023. The year was hard [1].",
            # A real heading that only starts with one of the words.
            f"{PROSE}\n\n## Sources of funding\nDonors gave more [2].",
            # No heading at all.
            f"{PROSE}\n[1] A.\n[2] B.",
            # A list with no prose before it is left as it is, never emptied.
            "References\n[1] A.\n[2] B.",
            "",
        ],
    )
    def test_strip_trailing_reference_list_when_not_a_trailing_list_then_untouched(
        self, text
    ):
        assert bc.strip_trailing_reference_list(text) == text

    def test_record_run_when_reference_list_appended_then_display_omits_it(self):
        brief = empty_brief("a")
        text = (
            "# Section a\n\nA claim [1]. Another [2].\n\n"
            "References\n[1] WFP. (2023). A.\n[2] WFP. (2023). B.\n"
        )
        bc.record_run(brief, "a", run(text, [src(1, "c1"), src(2, "c2")]), now_ms=1)
        section = bc.find_section(brief, "a")
        assert section["runs"][0]["content"] == text  # the original keeps it
        assert section["renumbered"]["content"] == "A claim [1]. Another [2]."
        assert section["renumbered"]["strippedReferenceList"] is True
        assert references(brief) == [(1, "s1", None), (2, "s2", None)]

    def test_record_run_when_no_reference_list_then_flag_is_false(self):
        brief = empty_brief("a")
        bc.record_run(brief, "a", run("A claim [1].", [src(1, "c1")]), now_ms=1)
        assert (
            bc.find_section(brief, "a")["renumbered"]["strippedReferenceList"] is False
        )

    def test_number_cited_only_in_reference_list_gets_no_display_number(self):
        brief = empty_brief("a", "b")
        text = "A claim [2].\n\n## Cited References\n- [1] WFP A.\n- [2] WFP B.\n- [3] WFP C."
        sources = [src(1, "c1"), src(2, "c2")]  # [3] has no source record at all
        bc.record_run(brief, "a", run(text, sources), now_ms=1)
        bc.record_run(brief, "b", run("B cites [1].", [src(1, "c1")]), now_ms=2)
        # Only the prose citation counts: c2 is 1, and c1 is first cited in b.
        assert references(brief) == [(1, "s2", None), (2, "s1", None)]
        section_a = bc.find_section(brief, "a")
        assert [s["index"] for s in section_a["renumbered"]["sources"]] == [1]
        assert section_a["runs"][0]["unresolved"] == []
        read = bc.expand_for_read(brief)
        assert read["sections"][0]["runs"][0]["citedCount"] == 1

    def test_trim_run_when_reference_list_appended_then_keeps_prose_citations_only(
        self,
    ):
        brief = empty_brief("a")
        text = "A claim [1].\n\nReferences\n[1] A.\n[2] B."
        sources = [src(1, "c1"), src(2, "c2")]
        for i in range(bc.RETAINED_TRIMMED_RUNS + 2):
            bc.record_run(brief, "a", run(text, sources), now_ms=i + 1)
        trimmed = bc.find_section(brief, "a")["runs"][0]
        assert trimmed["sourcesRetained"] == bc.SOURCES_TRIMMED
        assert [s["index"] for s in trimmed["sources"]] == [1]

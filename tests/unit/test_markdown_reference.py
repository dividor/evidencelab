"""The helpers that compare a parsed document's markdown with its reference."""

import pytest

from tests.integration.markdown_reference import (
    markdown_differences,
    normalize_markdown,
    parsed_markdown_path,
)

pytestmark = pytest.mark.unit

PARSED = (
    "## Findings\n\n![Image](/app/data/uneg/parsed/report/images/p1.png)\n\nText.  \n"
)


def test_normalize_markdown_when_image_links_then_paths_removed():
    assert normalize_markdown(PARSED) == "## Findings\n\n![Image]()\n\nText.\n"


def test_normalize_markdown_when_table_padding_differs_then_same():
    # An image path in one cell pads every row of its column.
    narrow = "| Year | Chart |\n|------|-------|\n| 2021 | ![Image](/a.png) |\n"
    wide = (
        "| Year   | Chart                       |\n"
        "|--------|-----------------------------|\n"
        "| 2021   | ![Image](/app/data/x/b.png) |\n"
    )

    assert normalize_markdown(narrow) == normalize_markdown(wide)
    assert normalize_markdown(wide) == (
        "| Year | Chart |\n| --- | --- |\n| 2021 | ![Image]() |\n"
    )


def test_normalize_markdown_when_cell_text_differs_then_not_same():
    assert normalize_markdown("| 2021 | 45% |\n") != normalize_markdown(
        "| 2021 | 46% |\n"
    )


def test_markdown_differences_when_same_apart_from_paths_then_empty(tmp_path):
    reference = tmp_path / "report.md"
    reference.write_text("## Findings\n\n![Image]()\n\nText.\n")

    assert markdown_differences(reference, PARSED) == ""


def test_markdown_differences_when_text_changed_then_diff_shown(tmp_path):
    reference = tmp_path / "report.md"
    reference.write_text("## Findings\n\n![Image]()\n\nText.\n")

    differences = markdown_differences(reference, PARSED.replace("Text.", "Txt."))

    assert "-Text." in differences
    assert "+Txt." in differences


def test_markdown_differences_when_update_set_then_reference_rewritten(
    tmp_path, monkeypatch
):
    reference = tmp_path / "report.md"
    reference.write_text("old\n")
    monkeypatch.setenv("UPDATE_MARKDOWN_REFERENCE", "1")

    assert markdown_differences(reference, PARSED) == ""
    assert reference.read_text() == "## Findings\n\n![Image]()\n\nText.\n"


def test_parsed_markdown_path_when_stored_under_data_then_mount_used(
    tmp_path, monkeypatch
):
    folder = tmp_path / "uneg" / "parsed" / "report"
    folder.mkdir(parents=True)
    (folder / "report.md").write_text("x")
    monkeypatch.setenv("DATA_MOUNT_PATH", str(tmp_path))

    assert parsed_markdown_path("data/uneg/parsed/report") == folder / "report.md"


def test_parsed_markdown_path_when_missing_then_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        parsed_markdown_path(str(tmp_path / "nothing"))

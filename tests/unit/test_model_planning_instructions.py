"""A model's planning instructions from config.json, and which prompt wins."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from pipeline.db import config as db_config
from ui.backend.auth.users import current_superuser
from ui.backend.routes import groups as groups_routes
from ui.backend.services import assistant_service
from ui.backend.services.assistant_graph import build_research_agent
from ui.backend.services.assistant_settings import (
    AssistantSettings,
    assistant_site_defaults,
    with_model_planning_instructions,
)

pytestmark = pytest.mark.unit

TUNED = "Write searches of 3 to 8 words in the words a report would use."
BUILT_IN_MARKER = "concrete gap"


@pytest.fixture
def models(monkeypatch):
    monkeypatch.setattr(
        db_config,
        "SUPPORTED_LLMS",
        db_config._load_llms(
            {
                "supported_llms": {
                    "tuned": {"model": "m-tuned", "planning_instructions": TUNED},
                    "plain": {"model": "m-plain"},
                }
            }
        ),
    )


def _planner(settings: AssistantSettings) -> str:
    with patch("ui.backend.services.assistant_graph.build_research_workflow") as build:
        build_research_agent(MagicMock(), "wfp", assistant_settings=settings)
    return build.call_args.args[2]


class TestLoadingConfig:
    def test_load_when_planning_instructions_set_then_kept_stripped(self):
        loaded = db_config._load_llms(
            {"supported_llms": {"m": {"planning_instructions": f"  {TUNED}\n"}}}
        )
        assert loaded["m"]["planning_instructions"] == TUNED

    def test_load_when_planning_instructions_absent_then_not_added(self):
        loaded = db_config._load_llms({"supported_llms": {"m": {"model": "x"}}})
        assert "planning_instructions" not in loaded["m"]

    def test_load_when_planning_instructions_at_limit_then_accepted(self):
        text = "x" * db_config.PLANNING_INSTRUCTIONS_MAX_CHARS
        loaded = db_config._load_llms(
            {"supported_llms": {"m": {"planning_instructions": text}}}
        )
        assert loaded["m"]["planning_instructions"] == text

    @pytest.mark.parametrize(
        "value", ["", "   \n", None, 42, ["line one"], "x" * 12001]
    )
    def test_load_when_planning_instructions_invalid_then_fails(self, value):
        with pytest.raises(
            ValueError, match=r"supported_llms\.m\.planning_instructions must be"
        ):
            db_config._load_llms(
                {"supported_llms": {"m": {"planning_instructions": value}}}
            )


class TestWhichPromptWins:
    def test_planner_when_group_sets_planning_prompt_then_group_wins(self, models):
        settings = with_model_planning_instructions(
            AssistantSettings(planningInstructions="Group's own plan."), "tuned"
        )
        planner = _planner(settings)
        assert "Group's own plan." in planner
        assert TUNED not in planner
        assert BUILT_IN_MARKER not in planner

    def test_planner_when_only_model_sets_instructions_then_model_wins(self, models):
        planner = _planner(
            with_model_planning_instructions(AssistantSettings(), "tuned")
        )
        assert TUNED in planner
        assert BUILT_IN_MARKER not in planner

    def test_planner_when_neither_is_set_then_built_in_file_is_used(self, models):
        planner = _planner(
            with_model_planning_instructions(AssistantSettings(), "plain")
        )
        assert BUILT_IN_MARKER in planner
        assert TUNED not in planner

    def test_planner_when_no_model_named_then_built_in_file_is_used(self, models):
        planner = _planner(with_model_planning_instructions(AssistantSettings(), None))
        assert BUILT_IN_MARKER in planner

    def test_planner_when_group_adds_instructions_then_added_to_model_text(
        self, models
    ):
        settings = with_model_planning_instructions(
            AssistantSettings(planningPrompt="Also check age groups."), "tuned"
        )
        planner = _planner(settings)
        assert "Also check age groups." in planner
        assert TUNED in planner

    def test_settings_when_model_applied_then_original_left_unchanged(self, models):
        original = AssistantSettings(searches=3)
        updated = with_model_planning_instructions(original, "tuned")
        assert original.planningInstructions is None
        assert updated.planningInstructions == TUNED
        assert updated.searches == 3

    def test_settings_when_run_has_no_group_settings_then_model_applies(self, models):
        assert with_model_planning_instructions(None, "tuned").planningInstructions == (
            TUNED
        )
        assert (
            with_model_planning_instructions(None, "plain").planningInstructions is None
        )


class TestResearchRun:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("model_key", "group", "expected"),
        [
            ("tuned", None, TUNED),
            ("tuned", AssistantSettings(planningInstructions="Group."), "Group."),
            ("plain", None, None),
        ],
    )
    async def test_research_when_model_has_instructions_then_agent_gets_them(
        self, models, monkeypatch, model_key, group, expected
    ):
        from ui.backend.utils import app_state

        seen = {}

        def fake_agent(*_args, **kwargs):
            seen.update(kwargs)
            raise RuntimeError("stop once the settings are chosen")

        monkeypatch.setattr(app_state, "validate_data_source", lambda name: name)
        monkeypatch.setattr(
            assistant_service, "_get_llm", lambda *_args, **_kwargs: MagicMock()
        )
        monkeypatch.setattr(assistant_service, "build_research_agent", fake_agent)

        events = [
            event
            async for event in assistant_service.stream_research_response(
                "school feeding", "wfp", model_key=model_key, assistant_settings=group
            )
        ]

        assert events[-1]["type"] == "error"
        assert seen["assistant_settings"].planningInstructions == expected


class TestGroupSettingsDefaults:
    def test_defaults_when_model_has_instructions_then_shows_them(self, models):
        assert assistant_site_defaults("tuned").planningInstructions == TUNED

    def test_defaults_when_model_has_none_then_shows_built_in(self, models):
        defaults = assistant_site_defaults("plain")
        assert BUILT_IN_MARKER in (defaults.planningInstructions or "")

    def test_defaults_when_no_model_then_shows_built_in(self, models):
        defaults = assistant_site_defaults()
        assert BUILT_IN_MARKER in (defaults.planningInstructions or "")

    def test_defaults_when_model_unknown_then_422(self, models):
        with pytest.raises(HTTPException) as error:
            assistant_site_defaults("missing")
        assert error.value.status_code == 422

    @pytest.mark.parametrize(
        ("query", "status", "expected"),
        [("?model=tuned", 200, TUNED), ("?model=missing", 422, None), ("", 200, None)],
    )
    def test_route_when_model_given_then_defaults_for_that_model(
        self, models, query, status, expected
    ):
        app = FastAPI()
        app.include_router(groups_routes.router, prefix="/groups")
        app.dependency_overrides[current_superuser] = lambda: MagicMock()
        response = TestClient(app).get(f"/groups/assistant-defaults{query}")
        assert response.status_code == status
        if status == 200:
            prompt = response.json()["planningInstructions"]
            if expected is None:
                assert BUILT_IN_MARKER in prompt
            else:
                assert prompt == expected

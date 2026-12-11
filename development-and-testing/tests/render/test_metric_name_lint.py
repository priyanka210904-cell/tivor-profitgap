"""§17 plain metric names (pg.render.lints.plain_metric_names): a registry label pasted mid-sentence is refused; the
same words opening a sentence, a bullet or a bold lead are ordinary (J-2026-41D95A 2026-12-05). Synthetic text."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pg.render import RenderContext
from pg.render.lints import plain_metric_names
from tests.render import render_world as rw

NAME = "Money to the related party"


def _ctx():
    job = rw.job()
    return RenderContext(replace(job, metric_defs={**job.metric_defs, "related_party_out": {"display_name": NAME}}),
                         "panel", "ai")


def _kinds(md: str) -> list[str]:
    sub = {"section_id": "panel", "markdown_with_placeholders": md, "claims": [], "actions": []}
    return [p.kind for p in plain_metric_names(sub, _ctx())]


@pytest.mark.parametrize("md", [f"{NAME} was large.", f"- {NAME} was large.", f"1. {NAME} was large.",
                                f"- **{NAME}** was large.", f"**{NAME}:** large.",
                                f"**Why:** {NAME} was large.", f"- **Proof:** {NAME} was large.",
                                f"Why: {NAME} was large."])
def test_a_name_that_opens_the_sentence_passes(md):
    assert _kinds(md) == []


@pytest.mark.parametrize("md", [f"In the main year the {NAME} was large.", f"- In the main year {NAME} was large.",
                                f"**Why:** In the main year the {NAME} was large."])
def test_a_name_pasted_mid_sentence_is_refused(md):
    assert _kinds(md) == ["metric_name_pasted"]

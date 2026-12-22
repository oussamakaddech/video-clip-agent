from __future__ import annotations

import asyncio
import json

import pytest

from clipagent.config import Settings
from clipagent.llm import (
    RefineContext,
    build_refine_agent,
    build_refine_request,
    refine_instructions_for,
)
from clipagent.models import Clip, ClipProposal, Segment
from clipagent.pipeline import Plan, plan_clips, refine_plan, save_report
from clipagent.refinement import (
    ClipRefinement,
    apply_refinements,
    sanitize_hook,
    validate_refined_bounds,
)
from clipagent.transcript import Transcript

SEGMENTS = [
    Segment(index=1, start=0.0, end=10.0, text="Introduction sans intérêt."),
    Segment(index=2, start=10.0, end=20.0, text="La clé c'est de commencer par là."),
    Segment(index=3, start=20.0, end=30.0, text="Le résultat est inattendu."),
    Segment(index=4, start=30.0, end=40.0, text="Voilà la conclusion."),
]


def _clip(index: int = 1, start: float = 10.0, end: float = 25.0) -> Clip:
    return Clip(index=index, start=start, end=end, title="Ancien", hook="Vieux hook", score=0.5)


def _transcript() -> Transcript:
    return Transcript(segments=list(SEGMENTS), source="vod.srt")


# --- Logique pure -----------------------------------------------------------
def test_sanitize_hook_cleans_without_uppercasing():
    cleaned = sanitize_hook("Alors   la clé c'est ceci ?", max_chars=40)
    assert cleaned == "la clé c'est ceci ?"
    assert sanitize_hook("x" * 80, max_chars=20).endswith("…")


def test_validate_refined_bounds_snaps_to_sentences():
    start, end, error = validate_refined_bounds(
        10.0, 20.0, 11.0, 28.0, duration=40.0, min_length=8, max_length=20, segments=SEGMENTS
    )
    assert error is None
    assert (start, end) == (10.0, 30.0)


def test_validate_refined_bounds_rejects_too_short_and_too_long():
    _, _, short = validate_refined_bounds(
        10.0, 30.0, 10.0, 14.0, duration=40.0, min_length=8, max_length=20, segments=SEGMENTS
    )
    assert short and "trop courte" in short
    _, _, long = validate_refined_bounds(
        10.0, 20.0, 0.0, 40.0, duration=40.0, min_length=8, max_length=20, segments=SEGMENTS
    )
    assert long and "trop longue" in long


def test_validate_refined_bounds_rejects_drift():
    start, end, error = validate_refined_bounds(
        10.0, 20.0, 30.0, 40.0, duration=40.0, min_length=8, max_length=20, segments=None
    )
    assert error and "éloigné" in error
    assert (start, end) == (10.0, 20.0)


def test_apply_refinements_updates_bounds_hook_title_peak():
    outcome = apply_refinements(
        [_clip()],
        [
            ClipRefinement(
                index=1,
                start=10.0,
                end=30.0,
                hook="Le résultat est inattendu ?",
                title="Nouveau titre",
                reason="Chute forte",
                score=0.9,
                peak=24.0,
            )
        ],
        duration=40.0,
        min_length=8,
        max_length=20,
        segments=SEGMENTS,
        hook_max_chars=40,
    )
    assert outcome.updated == 1
    assert outcome.rejected == []
    clip = outcome.clips[0]
    assert (clip.start, clip.end) == (10.0, 30.0)
    assert clip.hook == "Le résultat est inattendu ?"
    assert clip.title == "Nouveau titre"
    assert clip.reason == "Chute forte"
    assert clip.score == 0.9
    assert clip.peak == 24.0


def test_apply_refinements_rejects_peak_outside_clip():
    outcome = apply_refinements(
        [_clip()],
        [ClipRefinement(index=1, peak=99.0)],
        duration=40.0,
        min_length=8,
        max_length=20,
        segments=SEGMENTS,
    )
    assert outcome.updated == 0
    assert outcome.clips[0].peak is None
    assert any("pic rejeté" in message for message in outcome.rejected)


def test_apply_refinements_rejects_overlap_and_keeps_hook():
    clips = [_clip(1, 10.0, 20.0), _clip(2, 22.0, 32.0)]
    outcome = apply_refinements(
        clips,
        [ClipRefinement(index=1, start=10.0, end=30.0, hook="Hook valide")],
        duration=40.0,
        min_length=8,
        max_length=20,
        segments=None,
    )
    assert outcome.clips[0].start == 10.0
    assert outcome.clips[0].end == 20.0
    assert outcome.clips[0].hook == "Hook valide"
    assert any("chevauche l'extrait #2" in message for message in outcome.rejected)


def test_apply_refinements_ignores_unknown_index_and_does_not_mutate():
    original = _clip()
    outcome = apply_refinements(
        [original],
        [ClipRefinement(index=7, hook="x")],
        duration=40.0,
        min_length=8,
        max_length=20,
    )
    assert outcome.updated == 0
    assert any("#7 inconnu" in message for message in outcome.rejected)
    assert original.hook == "Vieux hook"
    assert outcome.clips[0] is not original


def test_apply_refinements_ignores_non_finite_values():
    outcome = apply_refinements(
        [_clip()],
        [ClipRefinement(index=1, start=float("nan"), score=float("inf"), peak=float("nan"))],
        duration=40.0,
        min_length=8,
        max_length=20,
    )
    assert outcome.updated == 0
    assert outcome.clips[0].start == 10.0
    assert outcome.clips[0].peak is None
    assert any("bornes rejetées" in message for message in outcome.rejected)


# --- Agent d'affinage (outils et prompt) ------------------------------------
def test_refine_instructions_include_hook_and_language_constraints():
    settings = Settings.from_env(api_key="sk-test", language="ar", style="tiktok")
    text = refine_instructions_for(settings)
    assert "MOMENT FORT" in text
    assert "HOOK" in text
    assert "ARABE" in text
    assert "42 caractères" in text


def test_refine_context_upserts_by_index():
    context = RefineContext(transcript=_transcript(), clips=[_clip()])
    assert context.clip(1) is not None
    assert context.clip(2) is None
    context.add(ClipRefinement(index=1, hook="premier"))
    context.add(ClipRefinement(index=1, hook="second"))
    assert len(context.refinements) == 1
    assert context.refinements[0].hook == "second"


def test_build_refine_request_contains_clip_windows_and_instructions():
    settings = Settings.from_env(api_key="sk-test", language="fr")
    context = RefineContext(
        transcript=_transcript(),
        clips=[_clip()],
        duration=40.0,
        min_clip=8.0,
        max_clip=20.0,
    )
    request = build_refine_request(settings, context, extra_instruction="Priorité au chiffre")
    assert "EXTRAIT #1 (index=1)" in request
    assert "10.0 s → 25.0 s" in request
    assert "La clé" in request
    assert "priorité au chiffre" in request.lower()
    assert "refine_clip" in request


def test_refine_agent_tools_behave_as_expected():
    pytest.importorskip("agents")
    from agents.tool_context import ToolContext

    settings = Settings.from_env(api_key="sk-test")
    context = RefineContext(transcript=_transcript(), clips=[_clip()], duration=40.0)
    agent = build_refine_agent(settings, context)
    names = [getattr(tool, "name", None) for tool in agent.tools]
    assert names == ["read_transcript", "refine_clip", "finish_refinement"]
    tools = {getattr(tool, "name", ""): tool for tool in agent.tools}

    async def invoke(name: str, args: dict):
        tool_context = ToolContext(
            context=context,
            tool_name=name,
            tool_call_id="call_test",
            tool_arguments=json.dumps(args),
        )
        return await tools[name].on_invoke_tool(tool_context, json.dumps(args))

    window = asyncio.run(invoke("read_transcript", {"start": 0, "end": 20}))
    assert "La clé" in window

    invalid = asyncio.run(invoke("refine_clip", {"index": 9, "hook": "x"}))
    assert "inconnu" in invalid

    message = asyncio.run(
        invoke(
            "refine_clip",
            {
                "index": 1,
                "start": 10.0,
                "end": 30.0,
                "hook": "La clé ? ",
                "title": "Titre",
                "reason": "Fort",
                "score": 0.8,
                "peak": 22.0,
            },
        )
    )
    assert "Extrait #1 affiné" in message
    assert context.refinements[0].peak == 22.0
    assert context.refinements[0].hook == "La clé ? "

    done = asyncio.run(invoke("finish_refinement", {}))
    assert "Affinage terminé" in done
    assert context.finished is True


# --- Pipeline ---------------------------------------------------------------
def _llm_settings(**overrides) -> Settings:
    return Settings.from_env(
        api_key="sk-test",
        num_clips=1,
        min_clip_seconds=8,
        max_clip_seconds=20,
        **overrides,
    )


def test_plan_clips_runs_refine_agent_after_llm(monkeypatch):
    import clipagent.llm as llm_module

    transcript = _transcript()
    proposals = [ClipProposal(start=10, end=25, title="Ancien", hook="Vieux hook")]
    calls = []

    monkeypatch.setattr(llm_module, "run_agent_chunked", lambda *a, **k: (list(proposals), 1))

    def fake_refine(tr, clips, settings, **kwargs):
        calls.append((list(clips), kwargs))
        return [
            ClipRefinement(
                index=clips[0].index,
                start=10.0,
                end=30.0,
                hook="Le résultat est inattendu ?",
                peak=24.0,
            )
        ]

    monkeypatch.setattr(llm_module, "run_refine_agent", fake_refine)
    plan = plan_clips(None, transcript, _llm_settings())

    assert plan.mode == "llm"
    assert plan.refined is True
    assert len(calls) == 1
    clip = plan.clips[0]
    assert (clip.start, clip.end) == (10.0, 30.0)
    assert clip.hook == "Le résultat est inattendu ?"
    assert clip.peak == 24.0
    assert plan.warnings == []


def test_plan_clips_skips_refine_when_disabled(monkeypatch):
    import clipagent.llm as llm_module

    transcript = _transcript()
    proposals = [ClipProposal(start=10, end=25, title="Ancien", hook="Vieux hook")]
    monkeypatch.setattr(llm_module, "run_agent_chunked", lambda *a, **k: (list(proposals), 1))

    def fail_refine(*args, **kwargs):  # pragma: no cover - ne doit pas être appelé
        raise AssertionError("run_refine_agent ne doit pas être appelé")

    monkeypatch.setattr(llm_module, "run_refine_agent", fail_refine)
    plan = plan_clips(None, transcript, _llm_settings(refine=False))

    assert plan.mode == "llm"
    assert plan.refined is False
    assert plan.clips[0].hook == "Vieux hook"


def test_plan_clips_keeps_clips_when_refine_fails(monkeypatch):
    import clipagent.llm as llm_module

    transcript = _transcript()
    proposals = [ClipProposal(start=10, end=25, title="Ancien", hook="Vieux hook")]
    monkeypatch.setattr(llm_module, "run_agent_chunked", lambda *a, **k: (list(proposals), 1))

    def boom(*args, **kwargs):
        raise RuntimeError("panne affinage")

    monkeypatch.setattr(llm_module, "run_refine_agent", boom)
    plan = plan_clips(None, transcript, _llm_settings())

    assert plan.mode == "llm"
    assert plan.refined is False
    assert plan.clips[0].hook == "Vieux hook"
    assert any("panne affinage" in warning for warning in plan.warnings)


def test_refine_plan_force_works_without_initial_llm(monkeypatch):
    import clipagent.llm as llm_module

    transcript = _transcript()
    plan = Plan(clips=[_clip()], duration=40.0, mode="heuristic")
    settings = _llm_settings(refine=False)
    monkeypatch.setattr(
        llm_module,
        "run_refine_agent",
        lambda *a, **k: [ClipRefinement(index=1, hook="Hook affiné", peak=18.0)],
    )
    plan = refine_plan(plan, transcript, settings, force=True)

    assert plan.refined is True
    assert plan.clips[0].hook == "Hook affiné"
    assert plan.clips[0].peak == 18.0


def test_refine_plan_without_api_key_warns_and_changes_nothing(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CLIPAGENT_API_KEY", raising=False)
    transcript = _transcript()
    plan = Plan(clips=[_clip()], duration=40.0, mode="narrative")
    settings = Settings.from_env(api_key=None, min_clip_seconds=8, max_clip_seconds=20)
    plan = refine_plan(plan, transcript, settings, force=True)

    assert plan.refined is False
    assert plan.clips[0].hook == "Vieux hook"
    assert any("aucune clé API" in warning for warning in plan.warnings)


def test_save_report_and_plan_dict_include_refinement_fields(tmp_path):
    plan = Plan(
        duration=40.0,
        mode="llm",
        refined=True,
        clips=[Clip(index=1, start=10, end=30, title="T", hook="H", peak=24.0)],
    )
    json_path, md_path = save_report(plan, tmp_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["refined"] is True
    assert data["clips"][0]["peak"] == 24.0
    assert "Affinage IA" in md_path.read_text(encoding="utf-8")


# --- CLI / API --------------------------------------------------------------
def test_cli_parses_refine_command_and_flag():
    from clipagent import cli, commands

    parser = cli.build_parser()
    args = parser.parse_args(["refine", "--plan", "p.json", "--transcript", "v.srt"])
    assert args.command == "refine"
    assert args.plan == "p.json"

    args_off = parser.parse_args(["plan", "--transcript", "a.srt", "--no-refine"])
    assert commands.settings_from_args(args_off).refine is False
    args_on = parser.parse_args(["plan", "--transcript", "a.srt", "--refine"])
    assert commands.settings_from_args(args_on).refine is True


def test_plan_from_json_reads_refined_and_peak(tmp_path):
    from clipagent.commands import plan_from_json

    path = tmp_path / "plan.json"
    path.write_text(
        json.dumps(
            {
                "duration": 40,
                "refined": True,
                "clips": [
                    {"index": 1, "start": 10, "end": 30, "title": "T", "hook": "H", "peak": 24.5}
                ],
            }
        ),
        encoding="utf-8",
    )
    plan = plan_from_json(path)
    assert plan.refined is True
    assert plan.clips[0].peak == 24.5


def test_api_request_supports_refine_option():
    pytest.importorskip("fastapi")
    from clipagent.api.schemas import ClipJobRequest
    from clipagent.service import ClipRequest

    assert ClipJobRequest(url="https://kick.com/x/videos/y").refine is None
    assert ClipJobRequest(url="https://kick.com/x/videos/y", refine=False).refine is False
    assert ClipRequest(refine=False).settings().refine is False
    assert ClipRequest().settings().refine is True

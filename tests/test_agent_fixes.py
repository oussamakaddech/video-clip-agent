from __future__ import annotations

import os

import pytest

import clipagent.llm as llm
from clipagent.config import Settings
from clipagent.models import ClipProposal
from clipagent.transcript import Transcript, parse_srt

SRT = "\n".join(
    f"{i}\n00:00:{(i - 1) * 6:02d},000 --> 00:00:{i * 6:02d},000\nPhrase numéro {i} de la transcription.\n"
    for i in range(1, 11)
)


def test_failed_chunk_keeps_proposals_from_other_chunks(monkeypatch):
    """Une portion en erreur ne doit pas effacer les propositions des autres."""
    captured: list = []
    calls: list[int] = []

    def fake_build_agent(settings, context):
        captured.append(context)
        return None

    def fake_run(agent, request, *, max_turns, run_config):
        index = len(calls)
        calls.append(index)
        if index == 0:
            captured[-1].add(ClipProposal(start=0, end=10, title="Premier"))
        else:
            raise RuntimeError("portion en échec")

    monkeypatch.setattr(llm, "build_agent", fake_build_agent)
    monkeypatch.setattr(llm, "_run_agent_sync", fake_run)

    settings = Settings.from_env(api_key="sk-test", chunk_chars=60)
    transcript = Transcript(segments=parse_srt(SRT))
    proposals, chunks = llm.run_agent_chunked(transcript, settings)

    assert chunks >= 2
    assert len(calls) == chunks
    assert [p.title for p in proposals] == ["Premier"]


def test_failed_chunks_without_result_raise(monkeypatch):
    """Si aucune portion ne produit rien et qu'une échoue, l'erreur remonte."""

    def fake_build_agent(settings, context):
        return None

    def fake_run(agent, request, *, max_turns, run_config):
        raise RuntimeError("réseau indisponible")

    monkeypatch.setattr(llm, "build_agent", fake_build_agent)
    monkeypatch.setattr(llm, "_run_agent_sync", fake_run)

    settings = Settings.from_env(api_key="sk-test", chunk_chars=60)
    transcript = Transcript(segments=parse_srt(SRT))
    with pytest.raises(RuntimeError, match="réseau indisponible"):
        llm.run_agent_chunked(transcript, settings)


def test_cli_key_overrides_environment(monkeypatch):
    """La clé passée en paramètre prime sur OPENAI_API_KEY déjà présente."""
    monkeypatch.setenv("OPENAI_API_KEY", "env-key")
    settings = Settings.from_env(api_key="cli-key")
    llm._export_credentials(settings)
    assert os.environ["OPENAI_API_KEY"] == "cli-key"

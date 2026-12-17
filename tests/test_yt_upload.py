"""Tests unitaires pour scripts/yt_upload.py (sans réseau ni OAuth)."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import yt_upload  # noqa: E402


def test_build_us_shorts_metadata_adds_shorts_and_us_fields():
    body = yt_upload.build_us_shorts_metadata(
        "This Killer Ran The Missing Persons Hotline",
        hook="This killer ran the missing hotline",
        creator="Trex10nyson",
        source_url="https://www.youtube.com/watch?v=q-YIGXJqcFc",
        privacy_status="public",
    )
    assert body["snippet"]["title"].endswith("#Shorts")
    assert len(body["snippet"]["title"]) <= 100
    assert body["snippet"]["categoryId"] == "20"
    assert body["snippet"]["defaultLanguage"] == "en"
    assert body["snippet"]["defaultAudioLanguage"] == "en"
    assert body["status"]["privacyStatus"] == "public"
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert body["recordingDetails"]["locationDescription"] == "New York, NY"
    assert "Credit: Trex10nyson" in body["snippet"]["description"]


def test_build_us_shorts_metadata_truncates_long_title_under_100():
    long_title = "A" * 130
    body = yt_upload.build_us_shorts_metadata(long_title)
    assert len(body["snippet"]["title"]) <= 100
    assert body["snippet"]["title"].endswith("#Shorts")


def test_build_us_shorts_metadata_rejects_publish_at_when_public():
    with pytest.raises(ValueError, match="publish_at"):
        yt_upload.build_us_shorts_metadata(
            "Test", privacy_status="public", publish_at="2026-12-07T17:00:00Z"
        )


def test_normalize_tags_dedupes_and_respects_budget():
    tags = yt_upload.normalize_tags(
        ["#GTA 6", "gta 6", "GTA VI", "x" * 200, "y" * 200, "z" * 200],
        max_total_chars=480,
    )
    assert tags[:2] == ["GTA 6", "GTA VI"]
    assert sum(len(t) for t in tags) + max(0, len(tags) - 1) <= 480


def test_queue_lifecycle_and_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    q_path = tmp_path / "queue.json"
    clip_a = tmp_path / "clip_a.mp4"
    clip_a.write_bytes(b"fake")

    data = yt_upload.load_queue(q_path)
    assert yt_upload.enqueue_item(data, file=clip_a, title="Clip A", creator="Trex10nyson") is True
    assert yt_upload.enqueue_item(data, file=clip_a, title="Clip A dup") is False
    yt_upload.save_queue(data, q_path)

    loaded = json.loads(q_path.read_text(encoding="utf-8"))
    assert len(loaded["items"]) == 1
    assert yt_upload.next_pending_item(loaded)["title"] == "Clip A"

    monkeypatch.setattr(
        yt_upload,
        "probe_video_specs",
        lambda p: {"width": 1080, "height": 1920, "duration": 30.0, "has_audio": True, "is_vertical_short": True},
    )
    rc = yt_upload.main(["--queue", str(q_path), "upload-next", "--dry-run"])
    assert rc == 0
    # Dry-run ne consomme pas la file d'attente.
    reloaded = yt_upload.load_queue(q_path)
    assert reloaded["items"][0]["status"] == "pending"


def test_next_us_publish_slots_uses_new_york_hours():
    # 2026-12-07 13:05 UTC == 08:05 EST (New York) -> premier créneau 12:00 EST (17:00 UTC)
    now = datetime(2026, 12, 7, 13, 5, tzinfo=timezone.utc)
    slots = yt_upload.next_us_publish_slots(3, hours=(12, 19), now_utc=now)
    assert slots == [
        "2026-12-07T17:00:00Z",
        "2026-12-08T00:00:00Z",
        "2026-12-08T17:00:00Z",
    ]

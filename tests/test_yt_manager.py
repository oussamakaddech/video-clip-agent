"""Tests unitaires pour scripts/yt_manager.py (purs, hors-ligne)."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import yt_manager  # noqa: E402


def test_rank_viral_candidates_filters_processed_live_old_and_short():
    now = 1_800_000_000.0
    entries = [
        {"id": "q-YIGXJqcFc", "timestamp": now - 3600, "duration": 900, "view_count": 999_999},  # déjà traité
        {"id": "live1234567", "timestamp": now - 3600, "duration": 900, "view_count": 500_000, "is_live": True},
        {"id": "shrt1234567", "timestamp": now - 3600, "duration": 50, "view_count": 500_000},  # < 3 min
        {"id": "old12345678", "timestamp": now - 100 * 3600, "duration": 900, "view_count": 500_000},  # > 72h
        {
            "id": "hotHeat1234",
            "title": "GTA 6 Insane Secret",
            "channel": "TGG",
            "timestamp": now - 4 * 3600,
            "duration": 1000,
            "view_count": 80_000,
            "heatmap": [{"start_time": 400, "end_time": 420, "value": 1.0}],
        },
        {
            "id": "warmNoHeat1",
            "title": "GTA 6 Gameplay",
            "channel": "Other",
            "timestamp": now - 10 * 3600,
            "duration": 1000,
            "view_count": 100_000,
        },
    ]
    ranked = yt_manager.rank_viral_candidates(
        entries, processed_ids={"q-YIGXJqcFc"}, now_ts=now, max_age_hours=72.0, min_duration_s=180.0
    )
    assert [c["id"] for c in ranked] == ["hotHeat1234", "warmNoHeat1"]
    assert ranked[0]["has_heatmap"] is True
    assert ranked[0]["window_start"] == 0.0
    assert ranked[0]["window_end"] == 900.0


def test_next_free_us_slots_skips_already_booked_slots():
    now = datetime(2026, 12, 15, 13, 0, tzinfo=timezone.utc)  # 08:00 EST
    queue = {
        "items": [
            {"id": "clip_a", "status": "uploaded", "publish_at": "2026-12-15T17:00:00Z"},
            {"id": "clip_b", "status": "uploaded", "publish_at": "2026-12-16T00:00:00Z"},
        ]
    }
    free = yt_manager.next_free_us_slots(2, queue, hours=(12, 19), now_utc=now)
    assert free == ["2026-12-16T17:00:00Z", "2026-12-17T00:00:00Z"]


def test_summarize_channel_videos_sorts_by_views():
    ch = {
        "id": "UC123",
        "snippet": {"title": "DreamPlay Gaming", "customUrl": "@dreamplay_gaming", "country": "US"},
        "statistics": {"viewCount": "12000", "subscriberCount": "15", "videoCount": "10"},
    }
    vids = [
        {"id": "v1", "snippet": {"title": "Low"}, "statistics": {"viewCount": "10", "likeCount": "1"}, "status": {"privacyStatus": "public"}},
        {"id": "v2", "snippet": {"title": "High"}, "statistics": {"viewCount": "5000", "likeCount": "250", "commentCount": "15"}, "status": {"privacyStatus": "public"}},
    ]
    summary = yt_manager.summarize_channel_videos(ch, vids)
    assert summary["top_videos"][0]["id"] == "v2"
    assert summary["top_videos"][0]["engagement_pct"] == 5.3


def test_optimize_video_seo_fixes_category_lang_tag_dump_and_adds_cta():
    video = {
        "id": "abc12345678",
        "contentDetails": {"duration": "PT40S"},
        "snippet": {
            "title": "Travis Scott – Burn This Shit Down (GTA VI)",
            "description": "gta 6,gta vi,gta 6 lucia,rockstar games,gta 6 shorts\n\n#GTA6 #Shorts",
            "tags": ["travis scott drake", "gta 5 shorts"],
            "categoryId": "22",
            "defaultLanguage": "fr",
            "defaultAudioLanguage": None,
        },
    }
    patch = yt_manager.optimize_video_seo(video)
    assert patch is not None
    sn = patch["snippet"]
    assert sn["title"].endswith("#Shorts")
    assert sn["categoryId"] == "20"
    assert sn["defaultLanguage"] == "en"
    assert sn["defaultAudioLanguage"] == "en"
    assert "gta 5 shorts" not in [t.lower() for t in sn["tags"]]
    assert "GTA 6" in sn["tags"]
    assert "gta 6,gta vi,gta 6 lucia" not in sn["description"]
    assert "Subscribe" in sn["description"]


def test_optimize_video_seo_skips_long_form_videos():
    long_vid = {
        "id": "longvid1234",
        "contentDetails": {"duration": "PT27M42S"},
        "snippet": {"title": "Sleep Restoration", "categoryId": "20", "tags": []},
    }
    assert yt_manager.optimize_video_seo(long_vid) is None


def test_score_channel_seo_flags_unset_country_and_bio_mismatch():
    ch = {
        "id": "UC123",
        "snippet": {
            "title": "DreamPlay Gaming",
            "customUrl": "@dreamplay_gaming",
            "description": "Welcome to your peaceful escape into relaxing sleep gaming and no commentary gameplay.",
        },
        "brandingSettings": {"channel": {"keywords": "\"sleep gaming\" \"calming video games\""}},
        "statistics": {"viewCount": "31000", "subscriberCount": "11", "videoCount": "20"},
    }
    res = yt_manager.score_channel_seo(ch)
    assert res["score"] < 50
    assert any("country is unset" in i.lower() for i in res["issues"])
    assert any("sleep/relaxing" in i.lower() for i in res["issues"])
    assert any("keywords" in i.lower() for i in res["issues"])


def test_score_video_seo_and_analyze_channel_and_seo():
    now = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)
    ch = {
        "id": "UC123",
        "snippet": {
            "title": "DreamPlay Gaming",
            "customUrl": "@dreamplay_gaming",
            "country": "US",
            "description": "Daily GTA 6 secrets, Easter eggs & viral gaming Shorts for US viewers. Subscribe for more!",
        },
        "brandingSettings": {"channel": {"keywords": "GTA 6, GTA 6 Shorts, Gaming Shorts"}},
        "statistics": {"viewCount": "10000", "subscriberCount": "50", "videoCount": "2"},
    }
    good_short = {
        "id": "good1234567",
        "contentDetails": {"duration": "PT28S"},
        "status": {"privacyStatus": "public"},
        "statistics": {"viewCount": "8000", "likeCount": "400", "commentCount": "25"},
        "snippet": {
            "title": "GTA 6 Secret Outfit Trick Loses Cops! #Shorts",
            "publishedAt": "2026-12-18T15:00:00Z",
            "description": "Swap your gym outfit mid-chase to lose the cops fast.\n\nSubscribe for daily GTA 6 Shorts!\n\n#Shorts #GTA6 #Gaming",
            "tags": ["GTA 6", "GTA 6 Secrets", "GTA 6 Tips", "GTA 6 Shorts"],
            "categoryId": "20",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
    }
    flawed_short = {
        "id": "bad12345678",
        "contentDetails": {"duration": "PT42S"},
        "status": {"privacyStatus": "public"},
        "statistics": {"viewCount": "2000", "likeCount": "10", "commentCount": "0"},
        "snippet": {
            "title": "POV: crazy clip happened today",
            "publishedAt": "2026-12-19T15:00:00Z",
            "description": "gta 6,gta vi,gta 6 lucia,rockstar games,gta 6 shorts,gaming",
            "tags": ["gta 5 shorts", "gta 6", "GTA 6"],
            "categoryId": "22",
            "defaultLanguage": "fr",
            "defaultAudioLanguage": None,
        },
    }
    report = yt_manager.analyze_channel_and_seo(ch, [good_short, flawed_short], now_utc=now)
    assert report["channel"]["score"] == 100
    assert report["videos"][0]["id"] == "good1234567"
    assert report["videos"][0]["seo_score"] == 100
    assert report["videos"][0]["retention_target"] == ">=65% avg viewed (sub-30s Short)"
    assert report["videos"][1]["seo_score"] < 40
    assert "gta 5 shorts" in report["bad_tags_found"]
    assert any("duplicate" in i.lower() for i in report["videos"][1]["issues"])

"""Senior YouTube Channel Manager : audit chaîne, veille virale, création de Shorts et file US.

Réutilise ``scripts/yt_upload.py`` (OAuth + file d'attente) et ``scripts/gta6.py``
(moments + style + contrôle qualité) pour piloter la chaîne en continu.

Usage :
    python scripts/yt_manager.py status
    python scripts/yt_manager.py audit
    python scripts/yt_manager.py seo-audit
    python scripts/yt_manager.py update-seo --dry-run
    python scripts/yt_manager.py discover --hours 48 --limit 12
    python scripts/yt_manager.py produce --auto --clips 3
    python scripts/yt_manager.py publish-slot --limit 2
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
YOUTUBE_DIR = ROOT / "output" / "youtube"
PROCESSED_PATH = YOUTUBE_DIR / "processed_sources.json"
RADAR_PATH = YOUTUBE_DIR / "viral_radar.json"
REPORT_PATH = YOUTUBE_DIR / "channel_report.md"
SEO_AUDIT_MD_PATH = YOUTUBE_DIR / "seo_audit.md"
SEO_AUDIT_JSON_PATH = YOUTUBE_DIR / "seo_audit.json"
HISTORY_PATH = YOUTUBE_DIR / "channel_history.json"
SOURCES_DIR = ROOT / "output" / "gta6" / "sources"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import yt_upload  # noqa: E402

UPLOAD_DATE_SORT = "&sp=CAI%253D"
DEFAULT_QUERIES = ("GTA 6", "GTA 6 secrets", "GTA 6 viral gameplay")
DEFAULT_SEEDED_SOURCES = ("q-YIGXJqcFc", "23-zTSgKwwA", "OIeLbmyraRQ")
VIDEO_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})")
ISO_DUR_RE = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")
BAD_TAGS = {
    "gta 5 shorts",
    "gta 6 netflix",
    "gta 6 mario easter egg",
    "gta 6 release date",
    "gta 6 leak",
    "gta 6 max health",
    "gta 6 how to get a garage",
    "gta 6 mount kalaga",
    "jorraptor gta 6",
}
GTA6_CORE_US_TAGS = [
    "GTA 6",
    "GTA VI",
    "Grand Theft Auto 6",
    "GTA 6 Shorts",
    "GTA 6 Secrets",
    "GTA 6 Gameplay",
    "GTA 6 Easter Eggs",
    "Rockstar Games",
    "Gaming Shorts",
    "YouTube Shorts",
]


def extract_video_id(url_or_id: str) -> str:
    raw = str(url_or_id or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", raw):
        return raw
    match = VIDEO_ID_RE.search(raw)
    return match.group(1) if match else raw


def load_processed_sources(path: Path = PROCESSED_PATH) -> dict[str, Any]:
    if not path.exists():
        return {"sources": {vid: {"seeded": True} for vid in DEFAULT_SEEDED_SOURCES}}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_processed_sources(data: dict[str, Any], path: Path = PROCESSED_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def mark_source_processed(
    video_id: str,
    *,
    title: str = "",
    channel: str = "",
    clips_added: int = 0,
    path: Path = PROCESSED_PATH,
) -> Path:
    data = load_processed_sources(path)
    sources = data.setdefault("sources", {})
    sources[extract_video_id(video_id)] = {
        "title": title,
        "channel": channel,
        "clips_added": clips_added,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    return save_processed_sources(data, path)


def pick_hot_window(info: dict[str, Any], window_seconds: float = 900.0) -> tuple[float, float]:
    """Choisit la fenêtre la plus rejouée (heatmap) ou les premières ``window_seconds``."""
    duration = float(info.get("duration") or 0.0)
    if duration <= 0:
        return (0.0, window_seconds)
    if duration <= window_seconds:
        return (0.0, round(duration, 1))

    heatmap = info.get("heatmap") or []
    if isinstance(heatmap, list) and heatmap:
        best = max(heatmap, key=lambda bucket: float(bucket.get("value") or 0.0))
        center = (float(best.get("start_time") or 0.0) + float(best.get("end_time") or 0.0)) / 2.0
        start = max(0.0, min(duration - window_seconds, center - window_seconds / 2.0))
        return (round(start, 1), round(min(duration, start + window_seconds), 1))

    # Évite les intros/menus longs sur VOD > 25 min sans heatmap.
    start = 120.0 if duration > 1500.0 else 0.0
    return (start, round(min(duration, start + window_seconds), 1))


def rank_viral_candidates(
    entries: list[dict[str, Any]],
    *,
    processed_ids: set[str],
    now_ts: float | None = None,
    max_age_hours: float = 72.0,
    min_duration_s: float = 180.0,
) -> list[dict[str, Any]]:
    """Filtre et classe les vidéos candidates par vélocité (vues/heure) et heatmap."""
    now = float(now_ts if now_ts is not None else time.time())
    ranked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for info in entries:
        vid = extract_video_id(info.get("id") or info.get("webpage_url") or "")
        if not vid or vid in processed_ids or vid in seen:
            continue
        if info.get("is_live"):
            continue
        duration = float(info.get("duration") or 0.0)
        if duration < min_duration_s:
            continue
        ts = info.get("timestamp") or info.get("release_timestamp")
        if not ts:
            continue
        age_h = max(0.25, (now - float(ts)) / 3600.0)
        if age_h > max_age_hours:
            continue
        views = int(info.get("view_count") or 0)
        vph = views / age_h
        has_heat = bool(info.get("heatmap"))
        score = round(vph * (1.25 if has_heat else 1.0), 1)
        start_s, end_s = pick_hot_window(info)
        seen.add(vid)
        ranked.append(
            {
                "id": vid,
                "url": info.get("webpage_url") or f"https://www.youtube.com/watch?v={vid}",
                "title": info.get("title") or "",
                "channel": info.get("channel") or info.get("uploader") or "",
                "views": views,
                "age_hours": round(age_h, 1),
                "views_per_hour": round(vph, 1),
                "duration_s": round(duration, 1),
                "has_heatmap": has_heat,
                "window_start": start_s,
                "window_end": end_s,
                "score": score,
            }
        )
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked


def next_free_us_slots(
    count: int,
    queue_data: dict[str, Any],
    *,
    hours: tuple[int, ...] = (12, 19),
    now_utc: datetime | None = None,
) -> list[str]:
    """Retourne ``count`` créneaux US libres (sans écraser les créneaux déjà réservés)."""
    if count <= 0:
        return []
    taken = {
        str(item["publish_at"])
        for item in (queue_data.get("items") or [])
        if item.get("publish_at")
    }
    pool = yt_upload.next_us_publish_slots(
        count + len(taken) + 4, hours=hours, now_utc=now_utc
    )
    return [slot for slot in pool if slot not in taken][:count]


def summarize_channel_videos(
    channel_item: dict[str, Any], video_items: list[dict[str, Any]]
) -> dict[str, Any]:
    """Calcule les métriques clés de la chaîne et classe les vidéos récentes."""
    snippet = channel_item.get("snippet") or {}
    stats = channel_item.get("statistics") or {}
    videos: list[dict[str, Any]] = []
    for v in video_items:
        vs = v.get("snippet") or {}
        st = v.get("statistics") or {}
        status = v.get("status") or {}
        views = int(st.get("viewCount") or 0)
        likes = int(st.get("likeCount") or 0)
        comments = int(st.get("commentCount") or 0)
        videos.append(
            {
                "id": v["id"],
                "title": vs.get("title") or "",
                "published_at": status.get("publishAt") or vs.get("publishedAt") or "",
                "privacy": status.get("privacyStatus") or "",
                "views": views,
                "likes": likes,
                "comments": comments,
                "engagement_pct": round(((likes + comments) / max(1, views)) * 100.0, 2),
                "url": f"https://www.youtube.com/watch?v={v['id']}",
            }
        )
    videos.sort(key=lambda x: x["views"], reverse=True)
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "channel_id": channel_item.get("id"),
        "title": snippet.get("title"),
        "handle": snippet.get("customUrl"),
        "country": snippet.get("country"),
        "views": int(stats.get("viewCount") or 0),
        "subscribers": int(stats.get("subscriberCount") or 0),
        "video_count": int(stats.get("videoCount") or 0),
        "top_videos": videos[:8],
        "scheduled_videos": [v for v in videos if v["privacy"] == "private" and v["published_at"]],
    }


def _format_audit_markdown(summary: dict[str, Any], queue_data: dict[str, Any]) -> str:
    items = queue_data.get("items") or []
    pending = sum(1 for x in items if x.get("status") == "pending")
    uploaded = sum(1 for x in items if x.get("status") == "uploaded")
    lines = [
        f"# Audit Chaîne YouTube — {summary.get('title')} ({summary.get('handle')})",
        "",
        f"- Date : `{summary['captured_at']}`",
        f"- Pays déclaré chaîne : `{summary.get('country') or 'non défini (à mettre sur US)'}`",
        f"- Vues totales : **{summary['views']:,}** · Abonnés : **{summary['subscribers']}** · Vidéos : **{summary['video_count']}**",
        f"- File Shorts locale : **`{pending}` en attente** · **`{uploaded}` envoyés**",
        "",
        "## Top vidéos par vues",
        "",
        "| Vues | Likes | Comms | Statut | Titre | Lien |",
        "|---|---|---|---|---|---|",
    ]
    for v in summary["top_videos"]:
        lines.append(
            f"| {v['views']:,} | {v['likes']} | {v['comments']} | {v['privacy']} | {v['title'][:55]} | {v['url']} |"
        )
    return "\n".join(lines) + "\n"


def score_channel_seo(channel_item: dict[str, Any]) -> dict[str, Any]:
    """Évalue la santé SEO globale de la chaîne (pays, bio, mots-clés, cohérence niche)."""
    sn = channel_item.get("snippet") or {}
    branding = (channel_item.get("brandingSettings") or {}).get("channel") or {}
    stats = channel_item.get("statistics") or {}
    desc = str(sn.get("description") or "").strip()
    keywords_raw = str(branding.get("keywords") or "").strip()
    country = sn.get("country") or branding.get("country")

    score = 0
    issues: list[str] = []
    recs: list[str] = []

    if country == "US":
        score += 25
    elif country:
        score += 10
        issues.append(f"Channel country is '{country}' instead of 'US'.")
        recs.append("Set Country of Residence to 'United States' in YouTube Studio if targeting US viewers.")
    else:
        issues.append("Channel country is unset (null).")
        recs.append("Set Country of Residence to 'United States' in YouTube Studio -> Settings -> Channel -> Basic info.")

    desc_low = desc.lower()
    if len(desc) >= 80:
        score += 20
    else:
        issues.append("Channel description is missing or too short.")
        recs.append("Write a clear 2–3 sentence English channel bio focused on viral gaming & GTA 6 Shorts.")

    if any(term in desc_low for term in ("sleep gaming", "no commentary", "relaxing", "ambient", "powerwash")):
        issues.append("Channel bio still describes 'sleep/relaxing/no commentary' gaming while top videos are GTA 6 Shorts.")
        recs.append("Align channel bio with GTA 6 secrets, viral gaming moments & daily Shorts to raise visitor->subscriber conversion.")
    elif any(term in desc_low for term in ("gta 6", "gta vi", "shorts", "viral", "gaming")):
        score += 20
    else:
        issues.append("Channel bio lacks core niche keywords (GTA 6 / Gaming Shorts).")
        recs.append("Include 'GTA 6', 'gaming Shorts', and what viewers get by subscribing in the first 2 lines.")

    kw_low = keywords_raw.lower()
    if keywords_raw:
        if any(term in kw_low for term in ("sleep gaming", "games for sleep", "calming", "ambient gameplay")):
            score += 5
            issues.append("Channel backend keywords still target 'sleep/ambient' gaming instead of GTA 6 / viral Shorts.")
            recs.append("Replace channel keywords with 6–10 focused terms: DreamPlay Gaming, GTA 6, GTA VI, GTA 6 Secrets, GTA 6 Shorts, Gaming Shorts.")
        else:
            score += 25
    else:
        issues.append("Channel backend keywords are empty.")
        recs.append("Add 6–10 focused channel keywords in YouTube Studio -> Settings -> Channel -> Basic info.")

    if sn.get("customUrl"):
        score += 10
    else:
        issues.append("Custom @handle is missing.")
        recs.append("Claim a memorable @handle in YouTube Studio -> Customization.")

    return {
        "channel_id": channel_item.get("id"),
        "title": sn.get("title"),
        "handle": sn.get("customUrl"),
        "country": country,
        "views": int(stats.get("viewCount") or 0),
        "subscribers": int(stats.get("subscriberCount") or 0),
        "video_count": int(stats.get("videoCount") or 0),
        "channel_keywords": keywords_raw,
        "score": min(100, score),
        "issues": issues,
        "recommendations": recs,
    }


def _retention_target_for_duration(duration_s: int) -> str:
    if duration_s <= 0:
        return "unknown"
    if duration_s <= 30:
        return ">=65% avg viewed (sub-30s Short)"
    if duration_s <= 65:
        return ">=50% avg viewed (30-60s Short)"
    return ">=40-50% AVD (long-form)"


def score_video_seo(
    video: dict[str, Any], *, now_utc: datetime | None = None
) -> dict[str, Any]:
    """Note SEO + signaux algorithme 2026 (0–100) pour une vidéo YouTube."""
    sn = video.get("snippet") or {}
    cd = video.get("contentDetails") or {}
    st = video.get("statistics") or {}
    status = video.get("status") or {}

    title = str(sn.get("title") or "").strip()
    desc = str(sn.get("description") or "")
    tags = [str(t).strip() for t in (sn.get("tags") or []) if str(t).strip()]
    dur_s = parse_iso_duration_seconds(cd.get("duration") or "")
    is_short = 0 < dur_s <= 65

    views = int(st.get("viewCount") or 0)
    likes = int(st.get("likeCount") or 0)
    comments = int(st.get("commentCount") or 0)
    engagement_pct = round(((likes + comments) / max(1, views)) * 100.0, 2) if views > 0 else 0.0

    pub_raw = str(status.get("publishAt") or sn.get("publishedAt") or "")
    views_per_day = 0.0
    age_days = 0.0
    if pub_raw:
        try:
            pub_dt = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
            now = now_utc or datetime.now(timezone.utc)
            age_days = max(0.05, (now - pub_dt).total_seconds() / 86400.0)
            if views > 0 and pub_dt <= now:
                views_per_day = round(views / age_days, 1)
        except ValueError:
            pass

    score = 0
    issues: list[str] = []

    # 1. Title packaging (25 pts)
    title_low = title.lower()
    if title:
        if len(title) <= 65:
            score += 10
        elif len(title) <= 85:
            score += 6
            issues.append(f"Title is {len(title)} chars (may truncate on mobile Shorts feed; aim <=60).")
        else:
            score += 2
            issues.append(f"Title is too long ({len(title)} chars); front-load hook & keep <=60 chars.")
        if is_short:
            if "#shorts" in title_low:
                score += 8
            else:
                issues.append("Short title missing #Shorts tag.")
        else:
            score += 8
        if title_low.startswith("pov:") or title_low.startswith("pov "):
            issues.append("Generic 'POV:' title — prefer specific game + curiosity hook.")
        elif any(k in title_low for k in ("gta", "fortnite", "reshine", "minecraft", "path of exile", "arc raiders")):
            score += 7
        else:
            score += 3
            issues.append("Front-load the game name inside the title for topic clustering.")
    else:
        issues.append("Title is empty.")

    # 2. Description hygiene & CTA (25 pts)
    desc_lines = [ln.strip() for ln in desc.splitlines() if ln.strip()]
    has_dump = any(_is_tag_dump_line(ln) for ln in desc_lines)
    hashtags = re.findall(r"#\w+", desc)
    if desc_lines:
        score += 5
    else:
        issues.append("Description is empty.")
    if has_dump:
        issues.append("Description contains comma-separated keyword dump (spam risk).")
    elif desc_lines:
        score += 7
    if "subscribe" in desc.lower():
        score += 7
    else:
        issues.append("Missing Subscribe CTA in description.")
    if 1 <= len(hashtags) <= 6:
        score += 6
    elif len(hashtags) > 15:
        issues.append(f"Too many hashtags ({len(hashtags)}); YouTube ignores >15 — use 2-5 focused hashtags.")
    elif len(hashtags) > 6:
        score += 3
        issues.append(f"{len(hashtags)} hashtags is slightly high; trim to 2-5 focused hashtags.")
    else:
        issues.append("Add 2-5 targeted hashtags (e.g. #Shorts #GTA6 #Gaming).")

    # 3. Tags discipline (20 pts)
    lower_tags = [t.lower() for t in tags]
    bad_found = sorted({t for t in lower_tags if t in BAD_TAGS})
    dup_count = len(lower_tags) - len(set(lower_tags))
    total_tag_chars = sum(len(t) for t in tags) + max(0, len(tags) - 1)
    if len(tags) == 0:
        issues.append("No tags set — add 3-10 focused topic/misspelling tags.")
    elif 3 <= len(tags) <= 15:
        score += 10
    elif len(tags) < 3:
        score += 5
        issues.append(f"Only {len(tags)} tag(s); add a few focused topic variations.")
    else:
        score += 6
        issues.append(f"{len(tags)} tags is heavy (2026 best practice: 3-12 tight tags).")
    if not bad_found:
        score += 5
    else:
        issues.append(f"Off-topic/spam tags present: {', '.join(bad_found)}.")
    if dup_count == 0 and total_tag_chars <= 480:
        score += 5
    else:
        if dup_count:
            issues.append(f"{dup_count} duplicate tag(s) found.")
        if total_tag_chars > 480:
            issues.append(f"Tags near/over YouTube 500-char limit ({total_tag_chars}).")

    # 4. Category & Language alignment (30 pts)
    cat_id = str(sn.get("categoryId") or "")
    def_lang = sn.get("defaultLanguage")
    aud_lang = sn.get("defaultAudioLanguage")
    if cat_id == "20":
        score += 10
    else:
        issues.append(f"Category is '{cat_id or 'unset'}' instead of '20' (Gaming).")
    if def_lang == "en":
        score += 10
    else:
        issues.append(f"defaultLanguage is '{def_lang}' instead of 'en'.")
    if aud_lang == "en":
        score += 10
    else:
        issues.append(f"defaultAudioLanguage is '{aud_lang}' instead of 'en'.")

    return {
        "id": video.get("id"),
        "title": title,
        "privacy": status.get("privacyStatus") or "",
        "publish_at": status.get("publishAt") or "",
        "published_at": sn.get("publishedAt") or "",
        "duration_s": dur_s,
        "is_short": is_short,
        "views": views,
        "likes": likes,
        "comments": comments,
        "engagement_pct": engagement_pct,
        "views_per_day": views_per_day,
        "age_days": round(age_days, 1),
        "category_id": cat_id,
        "default_language": def_lang,
        "default_audio_language": aud_lang,
        "tags_count": len(tags),
        "tags": tags,
        "hashtags_count": len(hashtags),
        "bad_tags": bad_found,
        "seo_score": min(100, score),
        "retention_target": _retention_target_for_duration(dur_s),
        "issues": issues,
        "url": f"https://www.youtube.com/shorts/{video.get('id')}" if is_short else f"https://www.youtube.com/watch?v={video.get('id')}",
    }


def analyze_channel_and_seo(
    channel_item: dict[str, Any],
    video_items: list[dict[str, Any]],
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Rapport complet d'audit chaîne + SEO/tags vidéo + priorités d'action 2026."""
    channel_report = summarize_channel_videos(channel_item, video_items)
    channel_seo = score_channel_seo(channel_item)
    scored_videos = [score_video_seo(v, now_utc=now_utc) for v in video_items]
    scored_videos.sort(key=lambda v: (v["views"], v["seo_score"]), reverse=True)

    tag_freq: dict[str, int] = {}
    bad_tags_seen: set[str] = set()
    for v in scored_videos:
        for t in v["tags"]:
            key = t.lower()
            tag_freq[key] = tag_freq.get(key, 0) + 1
        bad_tags_seen.update(v["bad_tags"])

    top_tags = sorted(tag_freq.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
    shorts = [v for v in scored_videos if v["is_short"]]
    avg_seo = round(sum(v["seo_score"] for v in scored_videos) / max(1, len(scored_videos)), 1)
    avg_shorts_seo = round(sum(v["seo_score"] for v in shorts) / max(1, len(shorts)), 1)
    avg_eng = round(
        sum(v["engagement_pct"] for v in shorts if v["views"] >= 50)
        / max(1, sum(1 for v in shorts if v["views"] >= 50)),
        2,
    )

    issue_counts: dict[str, int] = {}
    for v in scored_videos:
        for iss in v["issues"]:
            bucket = iss.split("(")[0].split(":")[0].strip()
            issue_counts[bucket] = issue_counts.get(bucket, 0) + 1
    top_issues = sorted(issue_counts.items(), key=lambda kv: -kv[1])[:8]

    priorities: list[str] = list(channel_seo["recommendations"])
    low_seo = [v for v in scored_videos if v["seo_score"] < 85]
    if low_seo:
        priorities.append(f"Run `python scripts/yt_manager.py update-seo` or review {len(low_seo)} video(s) scoring <85/100.")
    if shorts:
        sub_ratio = round((channel_seo["subscribers"] / max(1, channel_seo["views"])) * 1000, 2)
        if sub_ratio < 2.0:
            priorities.append(
                f"Sub conversion is {sub_ratio} subs/1K views (target >=2-5/1K): add an on-screen subscribe prompt at ~5s, link Shorts via Related Video, and tighten channel bio."
            )

    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "channel": channel_seo,
        "summary": {
            "total_videos": len(scored_videos),
            "shorts_count": len(shorts),
            "scheduled_count": len(channel_report["scheduled_videos"]),
            "avg_seo_score": avg_seo,
            "avg_shorts_seo_score": avg_shorts_seo,
            "avg_shorts_engagement_pct": avg_eng,
        },
        "top_tags": [{"tag": k, "count": c} for k, c in top_tags],
        "bad_tags_found": sorted(bad_tags_seen),
        "common_issues": [{"issue": k, "count": c} for k, c in top_issues],
        "priorities": priorities,
        "videos": scored_videos,
    }


def _format_seo_audit_markdown(report: dict[str, Any]) -> str:
    ch = report["channel"]
    sm = report["summary"]
    lines = [
        f"# YouTube SEO & Algorithm Audit — {ch.get('title')} ({ch.get('handle')})",
        "",
        f"- Date : `{report['captured_at']}`",
        f"- Channel Score : **{ch['score']}/100** | Country : `{ch.get('country') or 'UNSET'}`",
        f"- Reach : **{ch['views']:,}** views · **{ch['subscribers']}** subscribers · **{ch['video_count']}** videos",
        f"- Video SEO Avg : **{sm['avg_seo_score']}/100** (Shorts: **{sm['avg_shorts_seo_score']}/100**) · Avg Shorts Engagement : **{sm['avg_shorts_engagement_pct']}%**",
        f"- Scheduled : **{sm['scheduled_count']}** upcoming",
        "",
        "## Priority Actions",
        "",
    ]
    for p in report["priorities"] or ["No critical issues found."]:
        lines.append(f"- {p}")

    lines.extend(["", "## Channel Issues", ""])
    for iss in ch["issues"] or ["Channel branding & country look healthy."]:
        lines.append(f"- {iss}")

    lines.extend(["", "## Top Channel Tags (across uploads)", ""])
    if report["top_tags"]:
        lines.append(", ".join(f"`{t['tag']}` ({t['count']})" for t in report["top_tags"]))
    else:
        lines.append("_No tags found._")
    if report["bad_tags_found"]:
        lines.append("")
        lines.append("Flagged off-topic/spam tags: " + ", ".join(f"`{t}`" for t in report["bad_tags_found"]))

    lines.extend(
        [
            "",
            "## Video-by-Video SEO & Performance",
            "",
            "| SEO | Views | V/day | Eng% | Cat | Lang | Tags | Dur | Title | Issues |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for v in report["videos"]:
        issues_txt = "; ".join(v["issues"][:2]) if v["issues"] else "OK"
        lang_txt = f"{v['default_language']}/{v['default_audio_language']}"
        title_short = v["title"].replace("|", "/")[:48]
        lines.append(
            f"| {v['seo_score']} | {v['views']:,} | {v['views_per_day']:.0f} | {v['engagement_pct']:.2f}% | "
            f"{v['category_id']} | {lang_txt} | {v['tags_count']} | {v['duration_s']}s | [{title_short}]({v['url']}) | {issues_txt} |"
        )
    return "\n".join(lines) + "\n"


def _fetch_all_channel_videos(service) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ch_resp = service.channels().list(
        part="snippet,contentDetails,statistics,brandingSettings", mine=True
    ).execute()
    channels = ch_resp.get("items") or []
    if not channels:
        raise RuntimeError("Aucune chaîne associée au jeton OAuth.")
    channel = channels[0]
    uploads_pid = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    video_ids: list[str] = []
    page_token = None
    while True:
        pl = service.playlistItems().list(
            playlistId=uploads_pid, part="contentDetails", maxResults=50, pageToken=page_token
        ).execute()
        video_ids.extend(it["contentDetails"]["videoId"] for it in (pl.get("items") or []))
        page_token = pl.get("nextPageToken")
        if not page_token:
            break

    video_items: list[dict[str, Any]] = []
    for i in range(0, len(video_ids), 50):
        resp = service.videos().list(
            id=",".join(video_ids[i : i + 50]),
            part="snippet,contentDetails,status,statistics",
        ).execute()
        video_items.extend(resp.get("items") or [])
    return channel, video_items


def cmd_seo_audit(args: argparse.Namespace) -> int:
    service = yt_upload.get_youtube_service(
        client_secrets=Path(args.client_secrets),
        token_path=Path(args.token),
        interactive=False,
    )
    channel, video_items = _fetch_all_channel_videos(service)
    report = analyze_channel_and_seo(channel, video_items)

    SEO_AUDIT_MD_PATH.parent.mkdir(parents=True, exist_ok=True)
    SEO_AUDIT_MD_PATH.write_text(_format_seo_audit_markdown(report), encoding="utf-8")
    SEO_AUDIT_JSON_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "ok": True,
                "report_md": str(SEO_AUDIT_MD_PATH),
                "report_json": str(SEO_AUDIT_JSON_PATH),
                "channel_score": report["channel"]["score"],
                "country": report["channel"]["country"],
                "views": report["channel"]["views"],
                "subscribers": report["channel"]["subscribers"],
                "summary": report["summary"],
                "common_issues": report["common_issues"],
                "priorities": report["priorities"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    service = yt_upload.get_youtube_service(
        client_secrets=Path(args.client_secrets),
        token_path=Path(args.token),
        interactive=False,
    )
    ch_resp = service.channels().list(part="snippet,contentDetails,statistics", mine=True).execute()
    channels = ch_resp.get("items") or []
    if not channels:
        print(json.dumps({"ok": False, "error": "Aucune chaîne associée au jeton OAuth."}))
        return 1
    channel = channels[0]
    uploads_pid = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    pl_resp = service.playlistItems().list(
        playlistId=uploads_pid, part="contentDetails", maxResults=20
    ).execute()
    video_ids = [it["contentDetails"]["videoId"] for it in (pl_resp.get("items") or [])]
    video_items: list[dict[str, Any]] = []
    if video_ids:
        v_resp = service.videos().list(
            id=",".join(video_ids), part="snippet,statistics,status,contentDetails"
        ).execute()
        video_items = v_resp.get("items") or []

    summary = summarize_channel_videos(channel, video_items)
    queue_data = yt_upload.load_queue(Path(args.queue))

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(_format_audit_markdown(summary, queue_data), encoding="utf-8")

    history = []
    if HISTORY_PATH.exists():
        history = json.loads(HISTORY_PATH.read_text(encoding="utf-8-sig"))
    history.append(
        {
            "captured_at": summary["captured_at"],
            "views": summary["views"],
            "subscribers": summary["subscribers"],
            "video_count": summary["video_count"],
        }
    )
    HISTORY_PATH.write_text(json.dumps(history[-60:], ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "report": str(REPORT_PATH), **summary}, ensure_ascii=False, indent=2))
    return 0


def _ytdlp_json(url: str, extra: list[str] | None = None) -> dict[str, Any] | None:
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "-J", *(extra or []), url]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return None


def cmd_discover(args: argparse.Namespace) -> int:
    queries = args.queries or list(DEFAULT_QUERIES)
    urls: list[str] = []
    seen_urls: set[str] = set()
    for q in queries:
        slug = q.replace(" ", "+")
        flat = _ytdlp_json(
            f"https://www.youtube.com/results?search_query={slug}{UPLOAD_DATE_SORT}",
            ["--flat-playlist", "--playlist-end", str(args.limit)],
        )
        for entry in (flat or {}).get("entries") or []:
            url = entry.get("url") or ""
            if url and "/shorts/" not in url and url not in seen_urls:
                seen_urls.add(url)
                urls.append(url)

    with ThreadPoolExecutor(max_workers=4) as pool:
        infos = [info for info in pool.map(lambda u: _ytdlp_json(u, ["--skip-download"]), urls[:20]) if info]

    processed = set((load_processed_sources().get("sources") or {}).keys())
    ranked = rank_viral_candidates(
        infos,
        processed_ids=processed,
        max_age_hours=args.hours,
        min_duration_s=args.min_minutes * 60.0,
    )
    RADAR_PATH.parent.mkdir(parents=True, exist_ok=True)
    RADAR_PATH.write_text(
        json.dumps({"scanned_at": datetime.now(timezone.utc).isoformat(), "candidates": ranked}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({"ok": True, "count": len(ranked), "top": ranked[:5], "radar": str(RADAR_PATH)}, ensure_ascii=False, indent=2))
    return 0


def _pick_source(args: argparse.Namespace) -> dict[str, Any]:
    if args.url:
        info = _ytdlp_json(args.url, ["--skip-download"])
        if not info:
            raise SystemExit(f"Impossible de lire les métadonnées : {args.url}")
        start_s, end_s = pick_hot_window(info, window_seconds=args.window_minutes * 60.0)
        return {
            "id": extract_video_id(args.url),
            "url": info.get("webpage_url") or args.url,
            "title": info.get("title") or "",
            "channel": info.get("channel") or info.get("uploader") or "",
            "window_start": start_s,
            "window_end": end_s,
        }
    if not RADAR_PATH.exists():
        raise SystemExit("Aucun radar viral trouvé : lancez d'abord `python scripts/yt_manager.py discover`.")
    radar = json.loads(RADAR_PATH.read_text(encoding="utf-8-sig"))
    processed = set((load_processed_sources().get("sources") or {}).keys())
    for item in radar.get("candidates") or []:
        if item["id"] not in processed:
            return item
    raise SystemExit("Toutes les sources du radar ont déjà été traitées : relancez `discover`.")


def cmd_produce(args: argparse.Namespace) -> int:
    import gta6  # noqa: E402
    import gta6_style  # noqa: E402

    diag = gta6.prepare_environment()
    src = _pick_source(args)
    vid = src["id"]
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    local_mp4 = SOURCES_DIR / f"viral_{vid}.mp4"
    if not local_mp4.exists():
        dl_cmd = [
            sys.executable, "-m", "yt_dlp", "--no-warnings",
            "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/398+140/298+140/b[height<=1080]/b",
            "--merge-output-format", "mp4",
            "--download-sections", f"*{src['window_start']:.0f}-{src['window_end']:.0f}",
            "-o", str(local_mp4),
            src["url"],
        ]
        subprocess.run(dl_cmd, check=True)

    moments_rc = gta6.run_script("moments.py", [str(local_mp4), "--top", str(max(args.clips + 2, 5))])
    if moments_rc != 0:
        return moments_rc

    job = gta6._latest_job()
    candidates = json.loads((job / "candidates.json").read_text(encoding="utf-8-sig"))
    picks = (candidates.get("candidates") or [])[: args.clips]
    if not picks:
        print(json.dumps({"ok": False, "error": "Aucun moment retenu."}))
        return 1

    queue_data = yt_upload.load_queue(Path(args.queue))
    added: list[dict[str, Any]] = []
    for cand in picks:
        hooks = gta6.propose_hooks(cand.get("text", ""))
        hook = hooks[0] if hooks else (src["title"][:38] or "GTA 6 Secret Moment")
        mp4 = gta6_style.render(
            job,
            cand["n"],
            hook,
            cta="Follow for more GTA 6",
            kicker="GTA 6",
            layout=args.layout,
        )
        check_rc = gta6.run_script("check.py", [str(mp4)])
        if check_rc != 0:
            continue
        title = f"{hook} — GTA 6"
        if yt_upload.enqueue_item(
            queue_data,
            file=mp4,
            title=title,
            hook=hook,
            creator=src.get("channel") or "YouTube Creator",
            source_url=src["url"],
            summary=hook,
        ):
            added.append({"pick": cand["n"], "file": str(mp4), "title": title})

    yt_upload.save_queue(queue_data, Path(args.queue))
    mark_source_processed(
        vid, title=src.get("title", ""), channel=src.get("channel", ""), clips_added=len(added)
    )
    print(json.dumps({"ok": True, "ffmpeg": diag["ffmpeg"], "source": src, "added": added}, ensure_ascii=False, indent=2))
    return 0


def cmd_publish_slot(args: argparse.Namespace) -> int:
    queue_path = Path(args.queue)
    data = yt_upload.load_queue(queue_path)
    pending = [item for item in (data.get("items") or []) if item.get("status") == "pending"]
    if not pending:
        print(json.dumps({"ok": True, "published": [], "pending_remaining": 0}, indent=2))
        return 0
    batch = pending[: max(1, args.limit)]
    slots = next_free_us_slots(len(batch), data, hours=tuple(int(h) for h in args.hours))
    published: list[dict[str, Any]] = []
    for item, publish_at in zip(batch, slots):
        body = yt_upload.build_us_shorts_metadata(
            item["title"],
            hook=item.get("hook", ""),
            creator=item.get("creator", ""),
            source_url=item.get("source_url", ""),
            summary=item.get("summary", ""),
            tags=item.get("tags"),
            privacy_status="private",
            publish_at=publish_at,
            location=args.location,
        )
        try:
            res = yt_upload._perform_upload(
                video_path=Path(item["file"]),
                body=body,
                dry_run=args.dry_run,
                client_secrets=Path(args.client_secrets),
                token_path=Path(args.token),
            )
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "stopped_at": item["id"], "error": str(exc), "published": published}, indent=2))
            return 1
        if not args.dry_run:
            item["status"] = "uploaded"
            item["video_id"] = res["video_id"]
            item["youtube_url"] = res["youtube_url"]
            item["publish_at"] = publish_at
            item["uploaded_at"] = datetime.now(timezone.utc).isoformat()
            yt_upload.save_queue(data, queue_path)
        published.append({"id": item["id"], "publish_at": publish_at, "youtube_url": res.get("youtube_url", "dry-run")})
    print(json.dumps({"ok": True, "published": published, "pending_remaining": sum(1 for x in data["items"] if x.get("status") == "pending")}, ensure_ascii=False, indent=2))
    return 0


def parse_iso_duration_seconds(raw: str) -> int:
    """Convertit une durée ISO-8601 YouTube (ex. ``PT41S``, ``PT1M3S``) en secondes."""
    match = ISO_DUR_RE.match(str(raw or "").strip())
    if not match:
        return 0
    hours, minutes, seconds = (int(x or 0) for x in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def _is_tag_dump_line(line: str) -> bool:
    stripped = line.strip()
    if stripped.count(",") < 4:
        return False
    chunks = [part.strip() for part in stripped.split(",") if part.strip()]
    return len(chunks) >= 5 and all(len(c) <= 32 for c in chunks)


def _is_hashtag_only_line(line: str) -> bool:
    tokens = line.strip().split()
    return bool(tokens) and all(tok.startswith("#") for tok in tokens)


def optimize_video_seo(video: dict[str, Any]) -> dict[str, Any] | None:
    """Calcule les améliorations SEO US (titre, description, tags, catégorie, langue).

    Retourne ``None`` si la vidéo est déjà optimisée sans changement requis.
    """
    sn = video.get("snippet") or {}
    cd = video.get("contentDetails") or {}
    dur_s = parse_iso_duration_seconds(cd.get("duration") or video.get("duration") or "")
    if dur_s <= 0 or dur_s > 65:
        return None

    old_title = str(sn.get("title") or video.get("title") or "").strip()
    new_title = old_title
    if "#shorts" not in new_title.lower() and len(new_title) <= 92:
        new_title = f"{new_title} #Shorts"

    lower_blob = f"{old_title} {sn.get('description', video.get('description', ''))}".lower()
    is_fortnite = "fortnite" in lower_blob
    is_reshine = "reshine" in lower_blob or "antique phone" in lower_blob

    old_desc = str(sn.get("description") or video.get("description") or "")
    kept_lines: list[str] = []
    for line in old_desc.splitlines():
        s = line.strip()
        if not s:
            if kept_lines and kept_lines[-1] != "":
                kept_lines.append("")
            continue
        if _is_tag_dump_line(s) or _is_hashtag_only_line(s):
            continue
        kept_lines.append(s)
    while kept_lines and kept_lines[-1] == "":
        kept_lines.pop()

    if not kept_lines:
        kept_lines.append(new_title.replace("#Shorts", "").strip())
    if "subscribe" not in "\n".join(kept_lines).lower():
        cta = (
            "Subscribe for daily Fortnite viral clips & gaming Shorts!"
            if is_fortnite
            else "Subscribe for daily relaxing restoration & gaming Shorts!"
            if is_reshine
            else "Subscribe for daily GTA 6 secrets, reactions & viral Shorts!"
        )
        kept_lines.extend(["", cta])

    footer = (
        "#Shorts #Fortnite #FortniteClips #Gaming"
        if is_fortnite
        else "#Shorts #Reshine #Satisfying #Gaming"
        if is_reshine
        else "#Shorts #GTA6 #GTAVI #GrandTheftAuto6 #Gaming"
    )
    kept_lines.extend(["", footer])
    new_desc = "\n".join(kept_lines).strip()

    raw_tags = list(sn.get("tags") or video.get("tags") or [])
    filtered_existing = [
        t for t in raw_tags if str(t).strip().lower() not in BAD_TAGS
    ]
    if is_fortnite:
        boost = ["Fortnite", "Fortnite Shorts", "Fortnite IRL", "Fortnite Clips", "Gaming Shorts", "YouTube Shorts"]
    elif is_reshine:
        boost = ["Reshine", "Restoration Game", "Satisfying Gameplay", "Gaming Shorts", "YouTube Shorts"]
    else:
        extra_context: list[str] = []
        if "ishowspeed" in lower_blob:
            extra_context.extend(["IShowSpeed", "IShowSpeed GTA 6"])
        if "lucia" in lower_blob:
            extra_context.append("GTA 6 Lucia")
        if "jason" in lower_blob:
            extra_context.append("GTA 6 Jason")
        if "travis scott" in lower_blob:
            extra_context.extend(["Travis Scott", "Travis Scott GTA 6"])
        boost = [*extra_context, *GTA6_CORE_US_TAGS]

    new_tags = yt_upload.normalize_tags([*filtered_existing, *boost])
    new_category = "20"
    new_lang = "en"
    new_audio_lang = "en"

    old_category = str(sn.get("categoryId") or video.get("categoryId") or "")
    old_lang = sn.get("defaultLanguage") or video.get("defaultLanguage")
    old_audio = sn.get("defaultAudioLanguage") or video.get("defaultAudioLanguage")
    old_tags = [str(t) for t in raw_tags]

    changed = (
        new_title != old_title
        or new_desc != old_desc.strip()
        or new_tags != old_tags
        or new_category != old_category
        or old_lang != new_lang
        or old_audio != new_audio_lang
    )
    if not changed:
        return None
    return {
        "id": video["id"],
        "snippet": {
            "title": new_title,
            "description": new_desc,
            "tags": new_tags,
            "categoryId": new_category,
            "defaultLanguage": new_lang,
            "defaultAudioLanguage": new_audio_lang,
        },
        "changes": {
            "title_changed": new_title != old_title,
            "category": f"{old_category} -> {new_category}",
            "lang": f"{old_lang}/{old_audio} -> en/en",
            "tags_count": f"{len(old_tags)} -> {len(new_tags)}",
        },
    }


def cmd_update_seo(args: argparse.Namespace) -> int:
    service = yt_upload.get_youtube_service(
        client_secrets=Path(args.client_secrets),
        token_path=Path(args.token),
        interactive=False,
    )
    ch = service.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    uploads_pid = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    video_ids: list[str] = []
    page_token = None
    while True:
        pl = service.playlistItems().list(
            playlistId=uploads_pid, part="contentDetails", maxResults=50, pageToken=page_token
        ).execute()
        video_ids.extend(it["contentDetails"]["videoId"] for it in (pl.get("items") or []))
        page_token = pl.get("nextPageToken")
        if not page_token:
            break

    all_items: list[dict[str, Any]] = []
    for i in range(0, len(video_ids), 50):
        resp = service.videos().list(
            id=",".join(video_ids[i : i + 50]),
            part="snippet,contentDetails,status,statistics",
        ).execute()
        all_items.extend(resp.get("items") or [])

    planned: list[dict[str, Any]] = []
    for item in all_items:
        patch = optimize_video_seo(item)
        if patch:
            planned.append(patch)

    updated: list[dict[str, Any]] = []
    if not args.dry_run:
        for patch in planned:
            service.videos().update(
                part="snippet",
                body={"id": patch["id"], "snippet": patch["snippet"]},
            ).execute()
            updated.append({"id": patch["id"], "title": patch["snippet"]["title"], **patch["changes"]})
    else:
        for patch in planned:
            updated.append({"id": patch["id"], "title": patch["snippet"]["title"], **patch["changes"]})

    print(
        json.dumps(
            {
                "ok": True,
                "dry_run": args.dry_run,
                "scanned_videos": len(all_items),
                "shorts_to_update": len(planned),
                "results": updated,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    data = yt_upload.load_queue(Path(args.queue))
    items = data.get("items") or []
    processed = load_processed_sources()
    radar_count = 0
    if RADAR_PATH.exists():
        radar_count = len((json.loads(RADAR_PATH.read_text(encoding="utf-8-sig"))).get("candidates") or [])
    print(
        json.dumps(
            {
                "pending": sum(1 for x in items if x.get("status") == "pending"),
                "uploaded": sum(1 for x in items if x.get("status") == "uploaded"),
                "failed": sum(1 for x in items if x.get("status") == "failed"),
                "processed_sources": len(processed.get("sources") or {}),
                "radar_candidates": radar_count,
                "report_exists": REPORT_PATH.exists(),
                "seo_audit_exists": SEO_AUDIT_MD_PATH.exists(),
            },
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="yt_manager", description="Senior YouTube US Channel Manager.")
    parser.add_argument("--queue", default=str(yt_upload.DEFAULT_QUEUE))
    parser.add_argument("--client-secrets", default=str(yt_upload.DEFAULT_CLIENT_SECRETS))
    parser.add_argument("--token", default=str(yt_upload.DEFAULT_TOKEN))
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status").set_defaults(func=cmd_status)
    sub.add_parser("audit").set_defaults(func=cmd_audit)
    sub.add_parser("seo-audit", help="Analyse SEO/tags/algorithme 2026 de la chaîne et de chaque vidéo").set_defaults(
        func=cmd_seo_audit
    )

    p_disc = sub.add_parser("discover")
    p_disc.add_argument("--queries", nargs="*", default=None)
    p_disc.add_argument("--hours", type=float, default=72.0)
    p_disc.add_argument("--limit", type=int, default=12)
    p_disc.add_argument("--min-minutes", type=float, default=3.0)
    p_disc.set_defaults(func=cmd_discover)

    p_prod = sub.add_parser("produce")
    p_prod.add_argument("--url", default=None)
    p_prod.add_argument("--auto", action="store_true")
    p_prod.add_argument("--clips", type=int, default=3)
    p_prod.add_argument("--window-minutes", type=float, default=15.0)
    p_prod.add_argument("--layout", choices=["fill", "blur", "facecam"], default="blur")
    p_prod.set_defaults(func=cmd_produce)

    p_pub = sub.add_parser("publish-slot")
    p_pub.add_argument("--limit", type=int, default=2)
    p_pub.add_argument("--hours", nargs="+", type=int, default=[12, 19])
    p_pub.add_argument("--location", default="New York, NY")
    p_pub.add_argument("--dry-run", action="store_true")
    p_pub.set_defaults(func=cmd_publish_slot)

    p_seo = sub.add_parser("update-seo", help="Vérifie les Shorts et optimise tags/catégorie/langue/CTA SEO")
    p_seo.add_argument("--dry-run", action="store_true")
    p_seo.set_defaults(func=cmd_update_seo)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

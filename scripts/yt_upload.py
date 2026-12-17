"""Upload et file d'attente YouTube Shorts ciblés USA (YouTube Data API v3).

Conçu pour fonctionner en local avec une skill d'agent spécialisée YouTube US
et une automatisation planifiée sur le fuseau ``America/New_York``.

Usage :
    python scripts/yt_upload.py auth
    python scripts/yt_upload.py status
    python scripts/yt_upload.py upload-next --dry-run
    python scripts/yt_upload.py upload-next --privacy public
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
YOUTUBE_DIR = ROOT / "output" / "youtube"
DEFAULT_QUEUE = YOUTUBE_DIR / "upload_queue.json"
DEFAULT_CLIENT_SECRETS = YOUTUBE_DIR / "client_secrets.json"
DEFAULT_TOKEN = YOUTUBE_DIR / "token.json"

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]

DEFAULT_US_TAGS = [
    "GTA 6",
    "GTA VI",
    "Grand Theft Auto 6",
    "GTA 6 Shorts",
    "GTA 6 Secrets",
    "GTA 6 Clips",
    "Gaming Shorts",
    "YouTube Shorts",
]

VALID_PRIVACY = ("public", "private", "unlisted")


def _clean_text(value: str) -> str:
    return " ".join(str(value or "").split()).strip()


def normalize_tags(tags: list[str] | None, *, max_total_chars: int = 480) -> list[str]:
    """Déduplique les tags et respecte la limite de 500 caractères YouTube."""
    source = list(tags or DEFAULT_US_TAGS)
    kept: list[str] = []
    seen: set[str] = set()
    used = 0
    for raw in source:
        tag = _clean_text(raw).lstrip("#")
        if not tag:
            continue
        key = tag.lower()
        if key in seen:
            continue
        extra = len(tag) + (1 if kept else 0)
        if used + extra > max_total_chars:
            break
        seen.add(key)
        kept.append(tag)
        used += extra
    return kept


def build_us_shorts_metadata(
    title: str,
    *,
    hook: str = "",
    creator: str = "",
    source_url: str = "",
    summary: str = "",
    tags: list[str] | None = None,
    hashtags: list[str] | None = None,
    privacy_status: str = "public",
    publish_at: str | None = None,
    category_id: str = "20",
    location: str = "New York, NY",
    notify_subscribers: bool = True,
) -> dict[str, Any]:
    """Construit le corps JSON ``videos.insert`` optimisé YouTube Shorts US."""
    privacy = privacy_status.strip().lower()
    if privacy not in VALID_PRIVACY:
        raise ValueError(f"privacy_status invalide : {privacy_status}")
    if publish_at and privacy != "private":
        raise ValueError("publish_at exige privacy_status='private' sur YouTube")

    base_title = _clean_text(title or hook or "GTA 6 Viral Clip")
    if "#shorts" not in base_title.lower():
        suffix = " #Shorts"
        if len(base_title) + len(suffix) <= 100:
            base_title = base_title + suffix
        else:
            base_title = base_title[: 100 - len(suffix)].rstrip(" .,-–—") + suffix
    elif len(base_title) > 100:
        base_title = base_title[:99].rstrip() + "…"

    desc_parts: list[str] = []
    headline = _clean_text(summary or hook or base_title.replace("#Shorts", ""))
    if headline:
        desc_parts.append(headline)
    if creator or source_url:
        credit = "Credit: " + " — ".join(p for p in (_clean_text(creator), _clean_text(source_url)) if p)
        desc_parts.append(credit)
    hash_list = hashtags or ["#Shorts", "#GTA6", "#GTAVI", "#GrandTheftAuto6", "#Gaming"]
    clean_hashes = " ".join(
        h if h.startswith("#") else f"#{h}"
        for h in (_clean_text(x) for x in hash_list)
        if h
    )
    if clean_hashes:
        desc_parts.append(clean_hashes)

    snippet: dict[str, Any] = {
        "title": base_title,
        "description": "\n\n".join(desc_parts),
        "tags": normalize_tags(tags),
        "categoryId": str(category_id),
        "defaultLanguage": "en",
        "defaultAudioLanguage": "en",
    }
    status: dict[str, Any] = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": False,
        "embeddable": True,
        "publicStatsViewable": True,
    }
    if publish_at:
        status["publishAt"] = publish_at

    body: dict[str, Any] = {
        "snippet": snippet,
        "status": status,
        "notifySubscribers": bool(notify_subscribers),
    }
    if _clean_text(location):
        body["recordingDetails"] = {"locationDescription": _clean_text(location)}
    return body


def load_queue(queue_path: Path = DEFAULT_QUEUE) -> dict[str, Any]:
    """Charge la file d'attente JSON (ou retourne une file vide)."""
    if not queue_path.exists():
        return {"version": 1, "channel": "@dreamplay_gaming", "items": []}
    return json.loads(queue_path.read_text(encoding="utf-8-sig"))


def save_queue(data: dict[str, Any], queue_path: Path = DEFAULT_QUEUE) -> Path:
    """Écrit la file d'attente JSON sur disque."""
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    queue_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return queue_path


def enqueue_item(
    data: dict[str, Any],
    *,
    file: str | Path,
    title: str,
    hook: str = "",
    creator: str = "",
    source_url: str = "",
    summary: str = "",
    tags: list[str] | None = None,
) -> bool:
    """Ajoute un clip s'il n'est pas déjà présent (déduplication par chemin résolu)."""
    resolved = str(Path(file).resolve())
    items = data.setdefault("items", [])
    if any(str(Path(item["file"]).resolve()).lower() == resolved.lower() for item in items):
        return False
    items.append(
        {
            "id": f"clip_{len(items) + 1:03d}",
            "file": resolved,
            "title": title,
            "hook": hook,
            "creator": creator,
            "source_url": source_url,
            "summary": summary,
            "tags": tags or list(DEFAULT_US_TAGS),
            "status": "pending",
            "video_id": None,
            "youtube_url": None,
            "uploaded_at": None,
            "error": None,
        }
    )
    return True


def next_pending_item(data: dict[str, Any]) -> dict[str, Any] | None:
    """Retourne le prochain clip ``pending`` (ou ``None``)."""
    for item in data.get("items") or []:
        if item.get("status") == "pending":
            return item
    return None


def _us_eastern_tz(utc_dt: datetime) -> timezone:
    """Fuseau US Eastern (UTC-5 EST / UTC-4 EDT) sans dépendance tzdata sur Windows."""
    year = utc_dt.year
    # 2e dimanche de mars à 07:00 UTC -> passage EDT (-4)
    mar1 = datetime(year, 3, 1, tzinfo=timezone.utc)
    mar_sun2 = mar1 + timedelta(days=((6 - mar1.weekday()) % 7) + 7, hours=7)
    # 1er dimanche de novembre à 06:00 UTC -> retour EST (-5)
    nov1 = datetime(year, 11, 1, tzinfo=timezone.utc)
    nov_sun1 = nov1 + timedelta(days=(6 - nov1.weekday()) % 7, hours=6)
    return timezone(timedelta(hours=-4 if mar_sun2 <= utc_dt < nov_sun1 else -5))


def _resolve_tz(tz_name: str, ref_utc: datetime):
    try:
        return ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001 - Windows sans paquet tzdata
        return _us_eastern_tz(ref_utc)


def next_us_publish_slots(
    count: int,
    *,
    hours: tuple[int, ...] = (12, 19),
    tz_name: str = "America/New_York",
    now_utc: datetime | None = None,
    min_lead_minutes: int = 15,
) -> list[str]:
    """Génère ``count`` créneaux ISO-8601 UTC correspondant aux heures US choisies."""
    if count <= 0:
        return []
    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = now + timedelta(minutes=min_lead_minutes)
    local_day = now.astimezone(_resolve_tz(tz_name, now)).date()
    slots: list[str] = []
    day_offset = 0
    while len(slots) < count:
        day = local_day + timedelta(days=day_offset)
        for hour in sorted(set(hours)):
            probe_utc = datetime(day.year, day.month, day.day, hour, 0, 0, tzinfo=timezone.utc)
            tz = _resolve_tz(tz_name, probe_utc)
            candidate_utc = datetime(day.year, day.month, day.day, hour, 0, 0, tzinfo=tz).astimezone(
                timezone.utc
            )
            if candidate_utc >= cutoff:
                slots.append(candidate_utc.strftime("%Y-%m-%dT%H:%M:%SZ"))
                if len(slots) >= count:
                    break
        day_offset += 1
    return slots


def probe_video_specs(video_path: Path) -> dict[str, Any]:
    """Vérifie dimensions et durée d'un MP4 via PyAV (ou lève FileNotFoundError)."""
    if not video_path.exists():
        raise FileNotFoundError(f"Fichier vidéo introuvable : {video_path}")
    import av

    with av.open(str(video_path)) as container:
        vstream = next((s for s in container.streams if s.type == "video"), None)
        astream = next((s for s in container.streams if s.type == "audio"), None)
        if vstream is None:
            raise ValueError(f"Aucun flux vidéo dans {video_path}")
        duration = float(container.duration / 1_000_000) if container.duration else 0.0
        width = int(vstream.width or 0)
        height = int(vstream.height or 0)
        return {
            "width": width,
            "height": height,
            "duration": round(duration, 2),
            "has_audio": astream is not None,
            "is_vertical_short": height > width and duration <= 60.5,
        }


def get_youtube_service(
    *,
    client_secrets: Path = DEFAULT_CLIENT_SECRETS,
    token_path: Path = DEFAULT_TOKEN,
    interactive: bool = False,
):
    """Retourne un client ``googleapiclient`` authentifié OAuth 2.0 YouTube."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path))
    if creds and not set(SCOPES).issubset(set(creds.scopes or [])) and interactive:
        creds = None
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
        except RefreshError as exc:
            if not interactive:
                raise RuntimeError(
                    "Jeton OAuth expiré ou révoqué (les applis Google en mode Test expirent "
                    "au bout de 7 jours). Passez l'appli en Production dans Google Cloud Console "
                    "puis relancez `python scripts/yt_upload.py auth`."
                ) from exc
            creds = None
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError(
                f"Jeton OAuth absent ou expiré ({token_path}). "
                f"Lancez d'abord `python scripts/yt_upload.py auth`."
            )
        if not client_secrets.exists():
            raise FileNotFoundError(
                f"Fichier OAuth Google Cloud introuvable : {client_secrets}. "
                "Créez des identifiants OAuth Desktop sur Google Cloud Console "
                "(YouTube Data API v3) et enregistrez-les à cet emplacement."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), SCOPES)
        creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=creds)


def upload_video_file(
    video_path: Path,
    body: dict[str, Any],
    *,
    client_secrets: Path = DEFAULT_CLIENT_SECRETS,
    token_path: Path = DEFAULT_TOKEN,
) -> dict[str, Any]:
    """Téléverse un clip MP4 vers YouTube Shorts via ``videos.insert``."""
    from googleapiclient.http import MediaFileUpload

    notify = bool(body.pop("notifySubscribers", True))
    parts = ["snippet", "status"]
    if "recordingDetails" in body:
        parts.append("recordingDetails")

    youtube = get_youtube_service(
        client_secrets=client_secrets, token_path=token_path, interactive=False
    )
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(
        part=",".join(parts),
        body=body,
        notifySubscribers=notify,
        media_body=media,
    )
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response["id"]
    return {
        "video_id": video_id,
        "youtube_url": f"https://www.youtube.com/shorts/{video_id}",
        "response": response,
    }


def cmd_status(args: argparse.Namespace) -> int:
    data = load_queue(Path(args.queue))
    items = data.get("items") or []
    counts = {
        state: sum(1 for item in items if item.get("status") == state)
        for state in ("pending", "uploaded", "failed")
    }
    print(f"Queue: {args.queue}")
    print(f"Counts: pending={counts['pending']} uploaded={counts['uploaded']} failed={counts['failed']}")
    nxt = next_pending_item(data)
    if nxt:
        print(f"Next: [{nxt['id']}] {nxt['title']} -> {nxt['file']}")
    return 0


def cmd_auth(args: argparse.Namespace) -> int:
    service = get_youtube_service(
        client_secrets=Path(args.client_secrets),
        token_path=Path(args.token),
        interactive=True,
    )
    me = service.channels().list(part="snippet,statistics", mine=True).execute()
    channels = me.get("items") or []
    for ch in channels:
        print(f"Authenticated: {ch['snippet']['title']} ({ch['id']})")
    return 0


def _perform_upload(
    *,
    video_path: Path,
    body: dict[str, Any],
    dry_run: bool,
    client_secrets: Path,
    token_path: Path,
) -> dict[str, Any]:
    specs = probe_video_specs(video_path)
    if not specs["is_vertical_short"]:
        raise ValueError(
            f"Le clip {video_path.name} n'est pas un Short vertical <= 60.5s : {specs}"
        )
    if dry_run:
        return {"dry_run": True, "file": str(video_path), "specs": specs, "body": body}
    result = upload_video_file(
        video_path, body, client_secrets=client_secrets, token_path=token_path
    )
    result["specs"] = specs
    return result


def cmd_upload_next(args: argparse.Namespace) -> int:
    queue_path = Path(args.queue)
    data = load_queue(queue_path)
    item = next_pending_item(data)
    if item is None:
        print("Aucun clip en attente dans la file.", flush=True)
        return 0
    body = build_us_shorts_metadata(
        item["title"],
        hook=item.get("hook", ""),
        creator=item.get("creator", ""),
        source_url=item.get("source_url", ""),
        summary=item.get("summary", ""),
        tags=item.get("tags"),
        privacy_status=args.privacy,
        publish_at=args.publish_at,
        location=args.location,
        notify_subscribers=not args.no_notify,
    )
    try:
        res = _perform_upload(
            video_path=Path(item["file"]),
            body=body,
            dry_run=args.dry_run,
            client_secrets=Path(args.client_secrets),
            token_path=Path(args.token),
        )
    except Exception as exc:  # noqa: BLE001
        if not args.dry_run and isinstance(exc, (FileNotFoundError, ValueError)):
            item["status"] = "failed"
            item["error"] = str(exc)
            save_queue(data, queue_path)
        print(json.dumps({"ok": False, "id": item["id"], "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    if not args.dry_run:
        item["status"] = "uploaded"
        item["video_id"] = res["video_id"]
        item["youtube_url"] = res["youtube_url"]
        item["uploaded_at"] = datetime.now(timezone.utc).isoformat()
        item["error"] = None
        save_queue(data, queue_path)
    print(json.dumps({"ok": True, "id": item["id"], **res}, ensure_ascii=False, indent=2))
    return 0


def cmd_upload_schedule(args: argparse.Namespace) -> int:
    """Téléverse tous les clips en attente et programme leur sortie US (12h/19h New York)."""
    queue_path = Path(args.queue)
    data = load_queue(queue_path)
    pending = [item for item in (data.get("items") or []) if item.get("status") == "pending"]
    if args.limit and args.limit > 0:
        pending = pending[: args.limit]
    if not pending:
        print(json.dumps({"ok": True, "uploaded": [], "pending_remaining": 0}, indent=2))
        return 0

    hours = tuple(int(h) for h in args.hours)
    slots = next_us_publish_slots(len(pending), hours=hours)
    uploaded: list[dict[str, Any]] = []
    for item, publish_at in zip(pending, slots):
        body = build_us_shorts_metadata(
            item["title"],
            hook=item.get("hook", ""),
            creator=item.get("creator", ""),
            source_url=item.get("source_url", ""),
            summary=item.get("summary", ""),
            tags=item.get("tags"),
            privacy_status="private",
            publish_at=publish_at,
            location=args.location,
            notify_subscribers=not args.no_notify,
        )
        try:
            res = _perform_upload(
                video_path=Path(item["file"]),
                body=body,
                dry_run=args.dry_run,
                client_secrets=Path(args.client_secrets),
                token_path=Path(args.token),
            )
        except Exception as exc:  # noqa: BLE001
            if not args.dry_run and isinstance(exc, (FileNotFoundError, ValueError)):
                item["status"] = "failed"
                item["error"] = str(exc)
                save_queue(data, queue_path)
            print(
                json.dumps(
                    {
                        "ok": False,
                        "stopped_at": item["id"],
                        "error": str(exc),
                        "uploaded": uploaded,
                        "pending_remaining": sum(1 for x in data["items"] if x.get("status") == "pending"),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1

        entry = {"id": item["id"], "title": item["title"], "publish_at": publish_at}
        if not args.dry_run:
            item["status"] = "uploaded"
            item["video_id"] = res["video_id"]
            item["youtube_url"] = res["youtube_url"]
            item["publish_at"] = publish_at
            item["uploaded_at"] = datetime.now(timezone.utc).isoformat()
            item["error"] = None
            save_queue(data, queue_path)
            entry["video_id"] = res["video_id"]
            entry["youtube_url"] = res["youtube_url"]
        uploaded.append(entry)
        print(f"Scheduled [{item['id']}] -> {publish_at} ({entry.get('youtube_url', 'dry-run')})", flush=True)

    print(
        json.dumps(
            {
                "ok": True,
                "uploaded_count": len(uploaded),
                "uploaded": uploaded,
                "pending_remaining": sum(1 for x in data["items"] if x.get("status") == "pending"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_upload_one(args: argparse.Namespace) -> int:
    body = build_us_shorts_metadata(
        args.title,
        hook=args.hook,
        creator=args.creator,
        source_url=args.source_url,
        summary=args.summary,
        tags=args.tags,
        privacy_status=args.privacy,
        publish_at=args.publish_at,
        location=args.location,
        notify_subscribers=not args.no_notify,
    )
    res = _perform_upload(
        video_path=Path(args.file),
        body=body,
        dry_run=args.dry_run,
        client_secrets=Path(args.client_secrets),
        token_path=Path(args.token),
    )
    print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="yt_upload", description="Upload YouTube Shorts ciblés USA.")
    parser.add_argument("--queue", default=str(DEFAULT_QUEUE))
    parser.add_argument("--client-secrets", default=str(DEFAULT_CLIENT_SECRETS))
    parser.add_argument("--token", default=str(DEFAULT_TOKEN))
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Affiche la file d'attente").set_defaults(func=cmd_status)
    sub.add_parser("auth", help="Authentification OAuth 2.0 YouTube (1 fois)").set_defaults(func=cmd_auth)

    p_next = sub.add_parser("upload-next", help="Publie le prochain clip en attente")
    p_next.add_argument("--privacy", choices=VALID_PRIVACY, default="public")
    p_next.add_argument("--publish-at", default=None)
    p_next.add_argument("--location", default="New York, NY")
    p_next.add_argument("--no-notify", action="store_true")
    p_next.add_argument("--dry-run", action="store_true")
    p_next.set_defaults(func=cmd_upload_next)

    p_sched = sub.add_parser(
        "upload-schedule",
        help="Téléverse et programme les clips en attente à 12h/19h America/New_York",
    )
    p_sched.add_argument("--hours", nargs="+", type=int, default=[12, 19])
    p_sched.add_argument("--limit", type=int, default=0)
    p_sched.add_argument("--location", default="New York, NY")
    p_sched.add_argument("--no-notify", action="store_true")
    p_sched.add_argument("--dry-run", action="store_true")
    p_sched.set_defaults(func=cmd_upload_schedule)

    p_one = sub.add_parser("upload", help="Publie un MP4 spécifique")
    p_one.add_argument("file")
    p_one.add_argument("--title", required=True)
    p_one.add_argument("--hook", default="")
    p_one.add_argument("--creator", default="")
    p_one.add_argument("--source-url", default="")
    p_one.add_argument("--summary", default="")
    p_one.add_argument("--tags", nargs="*", default=None)
    p_one.add_argument("--privacy", choices=VALID_PRIVACY, default="public")
    p_one.add_argument("--publish-at", default=None)
    p_one.add_argument("--location", default="New York, NY")
    p_one.add_argument("--no-notify", action="store_true")
    p_one.add_argument("--dry-run", action="store_true")
    p_one.set_defaults(func=cmd_upload_one)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

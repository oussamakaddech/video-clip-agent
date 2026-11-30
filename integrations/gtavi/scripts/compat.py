"""Couche de compatibilité locale pour les scripts gtavi-claudecode.

Ajoutée par l'intégration (voir ``integrations/gtavi/README.md``). Elle ne
remplace aucune logique métier : elle rend les scripts amont exécutables sur ce
poste, où :

- ``ffmpeg`` n'est pas dans le ``PATH`` (le projet utilise le binaire embarqué
  ``imageio-ffmpeg``) ;
- ``ffprobe`` n'existe pas du tout (``imageio-ffmpeg`` ne fournit que ffmpeg).

Les appelants amont passent par ``common.tool()`` / ``common.ffprobe()`` ; ces
fonctions délèguent ici quand le binaire est absent.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path


def _from_env(name: str) -> str | None:
    value = os.environ.get(name)
    return value if value and Path(value).exists() else None


def imageio_ffmpeg() -> str | None:
    """Chemin du ffmpeg embarqué dans le paquet ``imageio-ffmpeg``."""
    explicit = _from_env("FFMPEG_BINARY")
    if explicit:
        return explicit
    try:
        import imageio_ffmpeg as iio

        path = iio.get_ffmpeg_exe()
        return path if path and Path(path).exists() else None
    except Exception:
        return None


def resolve_tool(name: str) -> str | None:
    """Comme ``shutil.which``, avec repli sur les binaires embarqués."""
    found = shutil.which(name)
    if found:
        return found
    if name in {"ffmpeg", "ffprobe"}:
        explicit = _from_env("FFPROBE_BINARY" if name == "ffprobe" else "FFMPEG_BINARY")
        if explicit:
            return explicit
    if name == "ffmpeg":
        return imageio_ffmpeg()
    return None


def ensure_path(bin_dir: str | Path) -> str:
    """Crée ``<bin_dir>/ffmpeg.exe`` et renvoie le répertoire (pour ``PATH``).

    yt-dlp (téléchargement par sections, muxing) et les scripts amont appellent
    ``ffmpeg`` par son nom : il faut donc un exécutable nommé exactement
    ``ffmpeg.exe`` dans le ``PATH``. On utilise un lien dur quand c'est possible
    (aucune copie de 80 Mo), sinon une copie.
    """
    bin_dir = Path(bin_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    target = bin_dir / "ffmpeg.exe"
    source = imageio_ffmpeg()
    if source and not target.exists():
        try:
            os.link(source, target)
        except OSError:
            shutil.copy2(source, target)
    return str(bin_dir)


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2})\.(\d+)")
_SIZE_RE = re.compile(r"(?<![\dA-Za-z])(\d{2,5})x(\d{2,5})(?![\dA-Za-z])")
_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s+fps")


def _probe_with_ffmpeg_stderr(path: str | Path) -> dict:
    """Repli final : lecture de ``ffmpeg -i`` (aucune dépendance Python)."""
    exe = resolve_tool("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg introuvable : impossible de sonder le média.")
    result = subprocess.run(
        [exe, "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    text = result.stderr or ""
    duration = 0.0
    match = _DURATION_RE.search(text)
    if match:
        hours, minutes, seconds, frac = match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + int(seconds) + float("0." + frac)
    streams: list[dict] = []
    for line in text.splitlines():
        if "Stream #" not in line:
            continue
        if "Video:" in line:
            size = _SIZE_RE.search(line)
            fps = _FPS_RE.search(line)
            streams.append({
                "codec_type": "video",
                "width": int(size.group(1)) if size else 0,
                "height": int(size.group(2)) if size else 0,
                "r_frame_rate": f"{float(fps.group(1)):.0f}/1" if fps else "0/1",
            })
        elif "Audio:" in line:
            streams.append({"codec_type": "audio"})
    return {"format": {"duration": duration}, "streams": streams}


def probe_json(path: str | Path) -> dict:
    """Équivalent minimal de ``ffprobe -v error -show_format -show_streams -of json``.

    Utilise PyAV (déjà présent via faster-whisper), puis ``ffmpeg -i``.
    """
    try:
        import av

        with av.open(str(path)) as container:
            duration = float(container.duration) / 1_000_000 if container.duration else 0.0
            streams = []
            for stream in container.streams:
                if stream.type == "video":
                    rate = stream.average_rate or stream.guessed_rate
                    streams.append({
                        "codec_type": "video",
                        "width": int(stream.codec_context.width or 0),
                        "height": int(stream.codec_context.height or 0),
                        "r_frame_rate": f"{rate.numerator}/{rate.denominator}" if rate else "0/1",
                    })
                elif stream.type == "audio":
                    streams.append({"codec_type": "audio"})
            if duration > 0:
                return {"format": {"duration": duration}, "streams": streams}
    except Exception:
        pass
    return _probe_with_ffmpeg_stderr(path)


def probe_brief(path: str | Path) -> str:
    """Résumé lisible (utilisé par les diagnostics du wrapper)."""
    data = probe_json(path)
    return json.dumps(data, ensure_ascii=False)

"""Couche ffmpeg : sonde, découpe, recadrage vertical, sous-titres, concat.

Les fonctions ``build_*`` renvoient des listes d'arguments testables sans
exécuter ffmpeg ; ``render_*`` les exécutent.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .editing import EditPlan


class FFmpegError(RuntimeError):
    """Erreur levée quand ffmpeg est introuvable ou échoue."""


def resolve_ffmpeg(explicit: str | None = None) -> str:
    """Retrouve l'exécutable ffmpeg (variable d'env, PATH, puis imageio-ffmpeg)."""
    candidates = [explicit, os.getenv("FFMPEG_BINARY")]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(candidate)
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:  # dépend optionnelle, fournit un binaire embarqué
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - dépend de l'environnement
        raise FFmpegError(
            "ffmpeg introuvable. Installez-le (winget install Gyan.FFmpeg) "
            "ou `pip install imageio-ffmpeg`, ou définissez FFMPEG_BINARY."
        ) from exc


def resolve_ffprobe(explicit: str | None = None) -> str | None:
    """Retrouve ffprobe (optionnel : sinon on retombe sur ffmpeg -i)."""
    for candidate in (explicit, os.getenv("FFPROBE_BINARY")):
        if candidate and Path(candidate).exists():
            return str(candidate)
    found = shutil.which("ffprobe")
    if found:
        return found
    return None


def run(command: list[str], *, timeout: int = 3600) -> subprocess.CompletedProcess:
    """Exécute une commande et lève une erreur lisible en cas d'échec."""
    try:
        result = subprocess.run(
        command, capture_output=True, text=True, timeout=timeout,
        encoding="utf-8", errors="replace",
    )
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"Commande expirée : {' '.join(command[:3])}…") from exc
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-8:]
        raise FFmpegError("Échec ffmpeg :\n" + "\n".join(tail))
    return result


@dataclass
class MediaInfo:
    """Métadonnées minimales d'un média."""

    duration: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_audio: bool = False

    @property
    def aspect_ratio(self) -> str:
        if not self.width or not self.height:
            return "unknown"
        return f"{self.width}x{self.height}"


def probe(video: str | Path, *, ffprobe_binary: str | None = None) -> MediaInfo:
    """Récupère durée / résolution / présence audio."""
    video = Path(video)
    ffprobe = resolve_ffprobe(ffprobe_binary)
    if ffprobe:
        command = [
            ffprobe,
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(video),
        ]
        data = json.loads(run(command).stdout or "{}")
        info = MediaInfo()
        info.duration = float(data.get("format", {}).get("duration", 0.0) or 0.0)
        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video" and not info.width:
                info.width = int(stream.get("width", 0) or 0)
                info.height = int(stream.get("height", 0) or 0)
                rate = stream.get("avg_frame_rate", "0/1")
                try:
                    num, den = rate.split("/")
                    info.fps = float(num) / float(den) if float(den) else 0.0
                except (ValueError, ZeroDivisionError):
                    info.fps = 0.0
            elif stream.get("codec_type") == "audio":
                info.has_audio = True
        return info

    # Repli : ffmpeg -i et lecture de "Duration" sur stderr.
    ffmpeg = resolve_ffmpeg()
    result = subprocess.run(
        [ffmpeg, "-i", str(video)], capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    text = result.stderr or ""
    info = MediaInfo()
    for line in text.splitlines():
        if "Duration:" in line:
            stamp = line.split("Duration:")[1].split(",")[0].strip()
            parts = stamp.split(":")
            if len(parts) == 3:
                info.duration = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if "Stream #" in line and "Video:" in line and "x" in line:
            for token in line.split():
                if "x" in token and token.replace("x", "").isdigit():
                    w, h = token.split("x")
                    info.width, info.height = int(w), int(h)
                    break
        if "Stream #" in line and "Audio:" in line:
            info.has_audio = True
    return info


def escape_filter_path(path: str | Path) -> str:
    """Échappe un chemin Windows pour les filtres ffmpeg (``subtitles=``)."""
    text = str(path).replace("\\", "/")
    text = text.replace(":", "\\:").replace("'", "\\'").replace("[", "\\[").replace("]", "\\]")
    return text


def build_crop_filter(width: int, height: int, *, crop: str | None = "center") -> str:
    """Filtre de recadrage 9:16 (ou 16:9) centré sur la source."""
    if crop and crop not in {"center", "top"}:
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height},setsar=1,format=yuv420p"
        )
    y_offset = "(ih-oh)/2" if crop != "top" else "0"
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height}:(iw-ow)/2:{y_offset},"
        f"setsar=1,format=yuv420p"
    )


def build_zoom_filter(width: int, height: int, zoom: float, *, fps: int = 25) -> str:
    """Filtre de zoom progressif (effet Ken Burns) : 1.0 = pas de zoom."""
    if zoom is None or zoom <= 1.001:
        return ""
    step = max(0.0005, (zoom - 1.0) / (fps * 3))
    return (
        f"zoompan=z='min(zoom+{step:.5f},{zoom:.3f})':d=1:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
    )


def build_punch_filter(
    width: int,
    height: int,
    zoom: float,
    *,
    focus_x: float = 0.5,
    focus_y: float = 0.5,
) -> str:
    """Zoom *punch-in* statique : recadre puis remet à la taille de sortie.

    Contrairement à ``build_zoom_filter`` (zoom progressif Ken Burns), ce
    cadrage est fixe pendant tout le plan : c'est la coupe entre deux plans
    qui crée l'effet de zoom (montage punch-in). ``focus_x`` / ``focus_y``
    déplacent la fenêtre de recadrage (0 = bord gauche/haut, 1 = droite/bas).
    """
    if zoom is None or zoom <= 1.001:
        return ""
    zoom = min(max(float(zoom), 1.001), 4.0)
    crop_w = max(2, int(round(width / zoom / 2.0)) * 2)
    crop_h = max(2, int(round(height / zoom / 2.0)) * 2)
    crop_w = min(crop_w, max(2, width - (width % 2)))
    crop_h = min(crop_h, max(2, height - (height % 2)))
    fx = min(1.0, max(0.0, float(focus_x)))
    fy = min(1.0, max(0.0, float(focus_y)))
    x = int(round((width - crop_w) * fx))
    y = int(round((height - crop_h) * fy))
    return (
        f"crop={crop_w}:{crop_h}:{x}:{y},"
        f"scale={width}:{height}:flags=lanczos"
    )


def _hex_rgb(color: str) -> tuple[int, int, int]:
    """Convertit ``#RRGGBB`` (ou ``#RRGGBBAA``) en triplet RGB 0-255."""
    value = str(color or "#FFFFFF").lstrip("#")
    if len(value) not in {6, 8}:
        value = "FFFFFF"
    try:
        return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    except ValueError:
        return 255, 255, 255


def build_facecam_filter_complex(
    width: int,
    height: int,
    face: "object",
    *,
    face_size: int = 320,
    position: str = "bottom-center",
    shape: str = "circle",
    margin: int = 140,
    content_top: bool = True,
    subs: str | None = None,
    layout: str = "split",
    top_ratio: float = 0.67,
    content_fit: str = "cover",
    sharpen: float = 0.6,
    enhance: bool = True,
    contrast: float | None = None,
    saturation: float | None = None,
    vignette: bool = False,
    border: int = 0,
    border_color: str = "#FFFFFF",
    input_label: str = "main",
    output_label: str = "v",
) -> str:
    """Chaîne de filtres « face cam ».

    - ``layout="split"`` : écran divisé — contenu sur les 2/3 du haut,
      visage du streamer sur le 1/3 du bas (format court) ;
    - ``layout="blurred"`` : contenu net en haut sur un fond flouté ;
    - ``layout="pip"`` : contenu plein cadre + visage en incrustation ;
    - ``shape="circle"`` : le visage est détouré en cercle (alpha via ``geq``) ;
    - ``border`` : liseré coloré autour du visage en incrustation (PiP).

    Les webm produits par MediaRecorder déclarent parfois une résolution
    d'en-tête fausse (ex. 284x160 pour des frames en 1280x720) : on normalise
    donc la taille **avant** le recadrage, sinon ffmpeg refuse le crop.

    ``input_label`` / ``output_label`` permettent d'utiliser cette chaîne dans
    un graphe multi-entrées (rendu multi-plans) sans changer le défaut.
    """
    x = int(max(0, face.x))  # type: ignore[attr-defined]
    y = int(max(0, face.y))  # type: ignore[attr-defined]
    w = int(max(8, face.width))  # type: ignore[attr-defined]
    h = int(max(8, face.height))  # type: ignore[attr-defined]
    frame_w = int(getattr(face, "frame_width", 0) or 0)
    frame_h = int(getattr(face, "frame_height", 0) or 0)
    normalize = f"scale={frame_w}:{frame_h}:flags=lanczos," if frame_w > 0 and frame_h > 0 else ""
    border = max(0, int(border or 0))
    face_size_out = face_size + 2 * border

    quality_chain = _build_quality_chain(
        sharpen=sharpen,
        enhance=enhance,
        contrast=contrast,
        saturation=saturation,
        vignette=False,
    )
    quality_prefix = f",{quality_chain}" if quality_chain else ""

    face_chain = (
        f"[face]{normalize}crop={w}:{h}:{x}:{y},"
        f"scale={face_size}:{face_size}:flags=lanczos{quality_prefix}"
    )
    if shape == "circle":
        radius = face_size / 2
        if border > 0:
            outer_radius = face_size_out / 2
            cr, cg, cb = _hex_rgb(border_color)
            face_chain += (
                f",format=rgba,pad={face_size_out}:{face_size_out}:{border}:{border}:color=0x00000000,"
                f"geq=r='if(lt(pow(X-{outer_radius:.0f},2)+pow(Y-{outer_radius:.0f},2),{radius * radius:.0f}),r(X,Y),{cr})':"
                f"g='if(lt(pow(X-{outer_radius:.0f},2)+pow(Y-{outer_radius:.0f},2),{radius * radius:.0f}),g(X,Y),{cg})':"
                f"b='if(lt(pow(X-{outer_radius:.0f},2)+pow(Y-{outer_radius:.0f},2),{radius * radius:.0f}),b(X,Y),{cb})':"
                f"a='if(lt(pow(X-{outer_radius:.0f},2)+pow(Y-{outer_radius:.0f},2),{outer_radius * outer_radius:.0f}),255,0)'"
            )
        else:
            face_chain += (
                ",format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
                f"a='if(lt(pow(X-{radius:.0f},{2})+pow(Y-{radius:.0f},{2}),{radius * radius:.0f}),255,0)'"
            )
    elif border > 0:
        cr, cg, cb = _hex_rgb(border_color)
        face_chain += (
            f",pad={face_size_out}:{face_size_out}:{border}:{border}:"
            f"color=0x{cr:02X}{cg:02X}{cb:02X}"
        )
    face_chain += "[facec]"

    parts: list[str] = []
    content_quality = f"{quality_chain}," if quality_chain else ""
    source = f"[{input_label}]"

    if layout == "cam-bottom":
        # Layout « référence » : contenu sur le haut, caméra du streamer
        # PLEIN CADRE sur la bande du bas.
        top_h = int(height * top_ratio)
        band = height - top_h
        if content_fit == "contain":
            # Contenu intégral sur fond flouté (aucun texte coupé sur les côtés).
            # Si la webcam est incrustée en bas de la source, on exclut sa bande
            # du flux haut pour ne pas afficher deux fois le visage du streamer.
            top_crop = ""
            if frame_h > 0 and y > int(frame_h * 0.42) and (y + h) >= int(frame_h * 0.80):
                clean_h = max(16, (y // 2) * 2)
                top_crop = f"crop=iw:{clean_h}:0:0,"
            parts.append(
                f"{source}split=3[ctbg][ct][cam];"
                f"[ctbg]{normalize}{top_crop}scale={width}:{top_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={width}:{top_h}:(iw-ow)/2:(ih-oh)/2,boxblur=28:4,eq=brightness=-0.10,setsar=1[cblur];"
                f"[ct]{normalize}{top_crop}scale={width}:{top_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"scale=trunc(iw/2)*2:trunc(ih/2)*2,{content_quality}setsar=1[cfg];"
                f"[cblur][cfg]overlay=0:(H-h)/2,pad={width}:{height}:0:0:color=black[ctop];"
                f"[cam]{normalize}crop={w}:{h}:{x}:{y},"
                f"scale={width}:{band}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={width}:{band}:(iw-ow)/2:(ih-oh)/2,{content_quality}setsar=1[camc]"
            )
        else:
            # Si la webcam est dans un coin latéral et que la zone haute tient à
            # côté d'elle, on décale la coupe horizontale pour éviter tout doublon.
            ct_chain = (
                f"[ct]{normalize}scale={width}:{top_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={width}:{top_h}:(iw-ow)/2:(ih-oh)/2"
            )
            if frame_w > 0 and frame_h > 0:
                need_w = max(16, (int(frame_h * width / max(1, top_h)) // 2) * 2)
                if need_w <= frame_w:
                    crop_x = None
                    if x >= need_w and x > frame_w * 0.50:
                        crop_x = max(0, x - need_w)
                    elif (x + w) <= (frame_w - need_w) and (x + w) < frame_w * 0.50:
                        crop_x = x + w
                    if crop_x is not None:
                        ct_chain = (
                            f"[ct]{normalize}crop={need_w}:{frame_h}:{crop_x}:0,"
                            f"scale={width}:{top_h}:flags=lanczos"
                        )
            parts.append(
                f"{source}split=2[ct][cam];"
                f"{ct_chain},{content_quality}setsar=1,"
                f"pad={width}:{height}:0:0:color=black[ctop];"
                f"[cam]{normalize}crop={w}:{h}:{x}:{y},"
                f"scale={width}:{band}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={width}:{band}:(iw-ow)/2:(ih-oh)/2,{content_quality}setsar=1[camc]"
            )
        parts.append(f"[ctop][camc]overlay=0:{top_h}[ov]")
    elif layout == "split":
        # Écran divisé : contenu net sur les 2/3 du haut (fond flouté pour
        # combler la letterbox), visage du streamer dans le 1/3 du bas.
        face_y = height - face_size_out - margin
        parts.append(
            f"{source}split=3[bg][ct][face];"
            f"[bg]{normalize}scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height}:(iw-ow)/2:(ih-oh)/2,boxblur=24:3[blurred];"
            f"[ct]{normalize}scale={width}:-2:flags=lanczos{quality_prefix}[ctop];"
            f"[blurred][ctop]overlay=0:0[bg2]"
        )
        parts.append(face_chain)
        parts.append(f"[bg2][facec]overlay=(W-w)/2:{face_y}[ov]")
    elif layout in {"pip", "circle", "cam-pip"}:
        # Contenu plein cadre et visage en incrustation (PiP).
        parts.append(
            f"{source}split=2[cbase][face];"
            f"[cbase]{normalize}scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height}:(iw-ow)/2:(ih-oh)/2,{content_quality}setsar=1,format=yuv420p[bg]"
        )
        parts.append(face_chain)
        parts.append("[bg][facec]overlay=" + _overlay_position(position, margin) + "[ov]")
    elif content_top:
        # Fond flouté (copie agrandie) + contenu net en haut.
        parts.append(
            f"{source}split=3[bg][ct][face];"
            f"[bg]{normalize}scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height}:(iw-ow)/2:(ih-oh)/2,boxblur=24:3[blurred];"
            f"[ct]{normalize}scale={width}:-2:flags=lanczos{quality_prefix}[ctop];"
            f"[blurred][ctop]overlay=0:0[bg2]"
        )
        parts.append(face_chain)
        parts.append("[bg2][facec]overlay=" + _overlay_position(position, margin) + "[ov]")
    else:
        parts.append(
            f"{source}split=2[cbase][face];"
            f"[cbase]{normalize}scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height}:(iw-ow)/2:(ih-oh)/2,{content_quality}setsar=1,format=yuv420p[bg]"
        )
        parts.append(face_chain)
        parts.append("[bg][facec]overlay=" + _overlay_position(position, margin) + "[ov]")

    if vignette:
        parts.append("[ov]vignette=PI/6[ov_vig]")
        ov_label = "ov_vig"
    else:
        ov_label = "ov"

    if subs:
        sub_path = escape_filter_path(subs)
        if str(subs).lower().endswith(".ass"):
            # Un ASS porte ses propres styles : ne surtout pas les écraser
            # (sinon l'accroche et les sous-titres perdent leur position).
            parts.append(f"[{ov_label}]subtitles='{sub_path}'[{output_label}]")
        else:
            style = (
                "FontName=Arial,FontSize=48,PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=1,MarginV=90,Alignment=2"
            )
            parts.append(f"[{ov_label}]subtitles='{sub_path}':force_style='{style}'[{output_label}]")
    else:
        parts.append(f"[{ov_label}]null[{output_label}]")
    return ";".join(parts)


def _overlay_position(position: str, margin: int) -> str:
    if position == "bottom-left":
        return f"40:H-h-{margin}"
    if position == "bottom-right":
        return f"W-w-40:H-h-{margin}"
    return f"(W-w)/2:H-h-{margin}"


def find_font(name: str = "arialbd.ttf") -> str | None:
    """Retrouve un fichier de police TrueType (pour le filtre drawtext)."""
    candidates = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name,
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate).replace("\\", "/").replace(":", "\\:")
    return None


def build_overlay_chain(
    video_label: str,
    *,
    width: int,
    height: int,
    logo: str | Path | None = None,
    logo_size: int = 120,
    logo_margin: int = 40,
) -> tuple[str, list[str]]:
    """Badge logo posé en haut à gauche (comme sur la vidéo de référence).

    Renvoie l'étiquette de sortie et les entrées ffmpeg supplémentaires.
    """
    parts: list[str] = []
    extra_inputs: list[str] = []
    current = video_label

    if logo:
        logo_path = Path(logo)
        if logo_path.exists():
            extra_inputs.append(str(logo_path))
            parts.append(f"[1:v]scale={logo_size}:-1[logo_s]")
            parts.append(f"[{current}][logo_s]overlay={logo_margin}:{logo_margin}[ov_logo]")
            current = "ov_logo"

    return current, extra_inputs


def build_sharpen_filter(strength: float = 0.6) -> str:
    """Accentuation après agrandissement : compense le flou de l'upscale.

    Une source 360p montée en 1080×1920 est molle ; un ``unsharp`` mesuré
    rend le texte lisible à nouveau.
    """
    if strength <= 0:
        return ""
    return f"unsharp=5:5:{strength:.2f}:5:5:0.0"


def build_enhance_filter(
    *,
    contrast: float = 1.06,
    brightness: float = 0.012,
    saturation: float = 1.08,
) -> str:
    """Ajustement léger du rendu (les écrans de stream sont souvent ternes)."""
    return (
        f"eq=contrast={contrast:.3f}:brightness={brightness:.3f}:saturation={saturation:.3f}"
    )


def _build_quality_chain(
    *,
    sharpen: float = 0.6,
    enhance: bool = True,
    contrast: float | None = None,
    saturation: float | None = None,
    vignette: bool = False,
) -> str:
    """Chaîne qualité (netteté + étalonnage + vignettage optionnel)."""
    filters: list[str] = []
    sharpen_filter = build_sharpen_filter(sharpen)
    if sharpen_filter:
        filters.append(sharpen_filter)
    if enhance or contrast is not None or saturation is not None:
        filters.append(
            build_enhance_filter(
                contrast=contrast if contrast is not None else 1.06,
                saturation=saturation if saturation is not None else 1.08,
            )
        )
    if vignette:
        filters.append("vignette=PI/6")
    return ",".join(filters)


def build_audio_filter(*, normalize: bool = True) -> str:
    """Filtre audio : coupe-bas 80 Hz + normalisation loudness (-14 LUFS)."""
    if not normalize:
        return ""
    return "highpass=f=80,loudnorm=I=-14:TP=-1.5:LRA=11"


def _subtitle_filter(subtitles: str | Path, *, subtitle_size: int | None = None) -> str:
    """Filtre ``subtitles`` : un ASS garde ses styles, un SRT est stylé ici."""
    sub_path = escape_filter_path(subtitles)
    if str(subtitles).lower().endswith(".ass"):
        # Un fichier ASS porte ses propres styles : ne surtout pas les écraser.
        return f"subtitles='{sub_path}'"
    size = subtitle_size if subtitle_size else 14
    style = (
        f"FontName=Arial,FontSize={size},PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=1,MarginV=48,Alignment=2"
    )
    return f"subtitles='{sub_path}':force_style='{style}'"


def _double_rate(rate: str) -> str:
    """Double un débit exprimé en bits/s ('8M' -> '16777216')."""
    text = str(rate).strip().upper()
    units = {"K": 1024, "M": 1024 * 1024, "G": 1024 * 1024 * 1024}
    if text and text[-1] in units:
        try:
            return str(int(float(text[:-1]) * units[text[-1]]) * 2)
        except ValueError:
            return text
    try:
        return str(int(float(text)) * 2)
    except ValueError:
        return text


def build_cut_command(
    ffmpeg: str,
    video: str | Path,
    output: str | Path,
    *,
    start: float,
    end: float,
    width: int = 1080,
    height: int = 1920,
    aspect: str = "9:16",
    subtitles: str | Path | None = None,
    fast: bool = False,
    crop: str | None = "center",
    subtitle_size: int | None = None,
    zoom: float = 1.0,
    fps: int = 30,
    face_box: object | None = None,
    face_size: int = 320,
    face_position: str = "bottom-center",
    face_shape: str = "circle",
    face_margin: int = 140,
    face_layout: str = "split",
    face_top_ratio: float = 0.67,
    face_border: int = 0,
    content_fit: str = "cover",
    logo: str | Path | None = None,
    logo_size: int = 120,
    sharpen: float = 0.6,
    enhance: bool = True,
    contrast: float | None = None,
    saturation: float | None = None,
    vignette: bool = False,
    audio_normalize: bool = True,
    crf: int = 18,
    encoder: str = "libx264",
    preset: str = "medium",
    audio_bitrate: str = "192k",
    max_rate: str = "8M",
) -> list[str]:
    """Commande de découpe d'un extrait (recodage + recadrage + sous-titres)."""
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    if fast:
        command += ["-ss", f"{max(0.0, start):.3f}", "-i", str(video)]
    else:
        command += ["-i", str(video), "-ss", f"{max(0.0, start):.3f}"]
    command += ["-t", f"{max(0.1, end - start):.3f}"]

    if face_box is not None:
        # Face cam : contenu en haut, caméra du streamer en bas.
        chain = build_facecam_filter_complex(
            width,
            height,
            face_box,
            face_size=face_size,
            position=face_position,
            shape=face_shape,
            margin=face_margin,
            content_top=True,
            subs=subtitles,
            layout=face_layout,
            top_ratio=face_top_ratio,
            content_fit=content_fit,
            sharpen=sharpen,
            enhance=enhance,
            contrast=contrast,
            saturation=saturation,
            vignette=vignette,
            border=face_border,
        )
        _label, logo_inputs = build_overlay_chain(
            "v", width=width, height=height, logo=logo, logo_size=logo_size
        )
        if logo_inputs:
            chain = chain.rsplit("[v]", 1)[0] + "[v_base]"
            chain += (
                f";[1:v]scale={logo_size}:-1:flags=lanczos[logo_s]"
                f";[v_base][logo_s]overlay=40:40[v]"
            )
            command += ["-i", *logo_inputs, "-filter_complex", chain]
        else:
            command += ["-filter_complex", chain]
        command += ["-map", "[v]", "-map", "0:a?"]
    else:
        filters = []
        if aspect == "9:16":
            filters.append(build_crop_filter(width, height, crop=crop))
        else:
            filters.append(
                f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={width}:{height}:-1:-1,setsar=1,format=yuv420p"
            )

        zoom_filter = build_zoom_filter(width, height, zoom, fps=fps)
        if zoom_filter:
            filters.append(zoom_filter)

        quality_chain = _build_quality_chain(
            sharpen=sharpen,
            enhance=enhance,
            contrast=contrast,
            saturation=saturation,
            vignette=vignette,
        )
        if quality_chain:
            filters.append(quality_chain)

        if subtitles:
            filters.append(_subtitle_filter(subtitles, subtitle_size=subtitle_size))

        vf_chain = ",".join(filters)
        _label, logo_inputs = build_overlay_chain(
            "0:v", width=width, height=height, logo=logo, logo_size=logo_size
        )
        if logo_inputs:
            graph = (
                f"[0:v]{vf_chain}[v_base];"
                f"[1:v]scale={logo_size}:-1:flags=lanczos[logo_s];"
                f"[v_base][logo_s]overlay=40:40[v]"
            )
            command += ["-i", *logo_inputs, "-filter_complex", graph, "-map", "[v]", "-map", "0:a?"]
        else:
            command += ["-vf", vf_chain]

    # Encodage : le codec est au choix (H.264 universel, H.265 plus compact,
    # VP9 pour YouTube). CRF = qualité (plus bas = mieux), preset = vitesse.
    if encoder == "libx265":
        video_args = ["-c:v", "libx265", "-preset", preset, "-crf", str(crf), "-tag:v", "hvc1"]
    elif encoder == "libvpx-vp9":
        video_args = ["-c:v", "libvpx-vp9", "-crf", str(crf), "-b:v", "0", "-row-mt", "1"]
    else:
        video_args = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]

    # Plafond de débit : sur un contenu très « grainy » (coucher de soleil, feu
    # d'artifice…), CRF 18 seul produit des fichiers énormes. Le plafond évite
    # ça sans différence visuelle à l'écran.
    video_args += ["-maxrate", str(max_rate), "-bufsize", str(_double_rate(max_rate))]

    audio_args: list[str] = []
    af = build_audio_filter(normalize=audio_normalize)
    if af:
        audio_args += ["-af", af]

    command += video_args + [
        "-profile:v", "high",
        "-level", "4.1",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        *audio_args,
        "-c:a", "aac",
        "-b:a", audio_bitrate,
        "-ar", "48000",
        "-movflags", "+faststart",
        str(output),
    ]
    return command


def build_edit_command(
    ffmpeg: str,
    video: str | Path,
    output: str | Path,
    *,
    plan: EditPlan,
    clip_start: float = 0.0,
    width: int = 1080,
    height: int = 1920,
    aspect: str = "9:16",
    subtitles: str | Path | None = None,
    crop: str | None = "center",
    fps: int = 30,
    face_box: object | None = None,
    face_size: int = 320,
    face_position: str = "bottom-center",
    face_shape: str = "circle",
    face_margin: int = 140,
    face_layout: str = "split",
    face_top_ratio: float = 0.67,
    face_border: int = 0,
    content_fit: str = "cover",
    logo: str | Path | None = None,
    logo_size: int = 120,
    sharpen: float = 0.6,
    enhance: bool = True,
    contrast: float | None = None,
    saturation: float | None = None,
    vignette: bool = False,
    audio_normalize: bool = True,
    crf: int = 18,
    encoder: str = "libx264",
    preset: str = "medium",
    audio_bitrate: str = "192k",
    max_rate: str = "8M",
    with_audio: bool = True,
    seek: str = "input",
) -> list[str]:
    """Commande de rendu **multi-plans** (coupes caméra + silences resserrés).

    Chaque morceau du plan est ouvert par son propre seek (``-ss`` avant
    ``-i``) : ffmpeg ne décode que les plages utiles, et la sortie concaténée
    démarre à 0 — les sous-titres sont donc écrits dans le référentiel de
    sortie (``Timeline.map_time``). Les filtres de cadrage (punch-in, face cam
    cam-bottom / PiP / split) sont appliqués morceau par morceau, puis les
    sous-titres et le logo par-dessus le flux concaténé.

    ``seek="filter"`` ouvre la source par morceau sans seek d'entrée et découpe
    avec ``trim``/``atrim`` : plus sûr pour les webm MediaRecorder des
    fragments navigateur (sans table de cues fiable), au prix d'un décodage
    complet du (court) fragment par morceau.
    """
    from .editing import Shot as _Shot

    pieces: list[_Shot] = list(plan.pieces)
    if not pieces:
        raise FFmpegError("Plan de montage vide : aucun morceau à rendre.")
    filter_seek = str(seek or "input").lower() == "filter"

    fps = max(1, int(fps or 30))
    frame = 1.0 / fps

    def piece_frames(piece: _Shot) -> tuple[int, int]:
        """Bornes du morceau en **images** (source), jamais vides."""
        start = max(0.0, float(clip_start) + piece.start)
        end = max(start + frame, float(clip_start) + piece.end)
        start_frame = int(round(start * fps))
        end_frame = max(start_frame + 1, int(round(end * fps)))
        return start_frame, end_frame

    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for piece in pieces:
        start_frame, end_frame = piece_frames(piece)
        if filter_seek:
            command += ["-i", str(video)]
        else:
            # Une image de marge : le filtre ``trim=end_frame`` coupe ensuite
            # exactement le nombre d'images voulu, sans dépendre des arrondis
            # de timestamp de ffmpeg.
            command += [
                "-ss", f"{start_frame / fps:.3f}",
                "-t", f"{(end_frame - start_frame + 1) / fps:.3f}",
                "-i", str(video),
            ]

    logo_path = Path(logo) if logo else None
    has_logo = bool(logo_path and logo_path.exists())
    if has_logo:
        command += ["-i", str(logo_path)]

    quality = _build_quality_chain(
        sharpen=sharpen,
        enhance=enhance,
        contrast=contrast,
        saturation=saturation,
        vignette=False,
    )
    parts: list[str] = []
    camera_layouts = {"cam-bottom", "pip", "split", "blur", "circle", "cam-pip"}

    for index, piece in enumerate(pieces):
        start_frame, end_frame = piece_frames(piece)
        source_start = start_frame / fps
        source_end = end_frame / fps
        frames = end_frame - start_frame
        video_input = f"{index}:v"
        if filter_seek:
            trimmed = f"t{index}"
            parts.append(
                f"[{index}:v]trim=start={source_start:.3f}:end={source_end:.3f},"
                f"setpts=PTS-STARTPTS[{trimmed}]"
            )
            video_input = trimmed
        if (
            piece.layout in camera_layouts
            and face_box is not None
        ):
            layout = "blurred" if piece.layout == "blur" else piece.layout
            chain = build_facecam_filter_complex(
                width,
                height,
                face_box,
                face_size=face_size,
                position=face_position,
                shape=face_shape,
                margin=face_margin,
                content_top=True,
                subs=None,
                layout=layout,
                top_ratio=face_top_ratio,
                content_fit=content_fit,
                sharpen=sharpen,
                enhance=enhance,
                contrast=contrast,
                saturation=saturation,
                vignette=False,
                border=face_border,
                input_label=video_input,
                output_label=f"raw{index}",
            )
            parts.append(chain)
            parts.append(
                f"[raw{index}]setpts=PTS-STARTPTS,fps={fps},trim=end_frame={frames},"
                f"setpts=PTS-STARTPTS,setsar=1,format=yuv420p[v{index}]"
            )
        else:
            if aspect == "9:16":
                base = build_crop_filter(width, height, crop=crop)
            else:
                base = (
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                    f"pad={width}:{height}:-1:-1,setsar=1,format=yuv420p"
                )
            if filter_seek:
                chain = f"[{video_input}]{base}"
            else:
                chain = f"[{video_input}]setpts=PTS-STARTPTS,{base}"
            punch = build_punch_filter(
                width,
                height,
                piece.zoom,
                focus_x=piece.focus_x,
                focus_y=piece.focus_y,
            )
            if punch:
                chain += f",{punch}"
            if quality:
                chain += f",{quality}"
            chain += (
                f",fps={fps},trim=end_frame={frames},setpts=PTS-STARTPTS,"
                f"setsar=1,format=yuv420p[v{index}]"
            )
            parts.append(chain)

        if with_audio:
            if filter_seek:
                parts.append(
                    f"[{index}:a]atrim=start={source_start:.3f}:end={source_end:.3f},"
                    f"asetpts=PTS-STARTPTS,"
                    f"aformat=sample_rates=48000:channel_layouts=stereo[a{index}]"
                )
            else:
                parts.append(
                    f"[{index}:a]atrim=end={frames / fps:.3f},"
                    f"asetpts=PTS-STARTPTS,"
                    f"aformat=sample_rates=48000:channel_layouts=stereo[a{index}]"
                )

    count = len(pieces)
    if count == 1:
        parts.append("[v0]null[vcat]")
        if with_audio:
            parts.append("[a0]anull[acat]")
    else:
        video_inputs = "".join(f"[v{index}]" for index in range(count))
        parts.append(f"{video_inputs}concat=n={count}:v=1:a=0[vcat]")
        if with_audio:
            audio_inputs = "".join(f"[a{index}]" for index in range(count))
            parts.append(f"{audio_inputs}concat=n={count}:v=0:a=1[acat]")

    current = "vcat"
    if vignette:
        parts.append(f"[{current}]vignette=PI/6[v_vig]")
        current = "v_vig"
    if subtitles:
        parts.append(f"[{current}]{_subtitle_filter(subtitles)}[v_sub]")
        current = "v_sub"
    if has_logo:
        logo_stream = count  # premier index d'entrée après les morceaux
        parts.append(f"[{logo_stream}:v]scale={logo_size}:-1:flags=lanczos[logo_s]")
        parts.append(f"[{current}][logo_s]overlay=40:40[v]")
    else:
        parts.append(f"[{current}]null[v]")

    if with_audio:
        audio_filter = build_audio_filter(normalize=audio_normalize)
        if audio_filter:
            parts.append(f"[acat]{audio_filter}[a]")
        else:
            parts.append("[acat]anull[a]")

    command += ["-filter_complex", ";".join(parts), "-map", "[v]"]
    if with_audio:
        command += ["-map", "[a]"]

    if encoder == "libx265":
        video_args = ["-c:v", "libx265", "-preset", preset, "-crf", str(crf), "-tag:v", "hvc1"]
    elif encoder == "libvpx-vp9":
        video_args = ["-c:v", "libvpx-vp9", "-crf", str(crf), "-b:v", "0", "-row-mt", "1"]
    else:
        video_args = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
    video_args += ["-maxrate", str(max_rate), "-bufsize", str(_double_rate(max_rate))]

    command += video_args + [
        "-profile:v", "high",
        "-level", "4.1",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
    ]
    if with_audio:
        command += [
            "-c:a", "aac",
            "-b:a", audio_bitrate,
            "-ar", "48000",
        ]
    command += ["-movflags", "+faststart", str(output)]
    return command


def build_thumbnail_command(
    ffmpeg: str,
    video: str | Path,
    output: str | Path,
    *,
    timestamp: float,
    width: int = 720,
) -> list[str]:
    """Commande d'extraction d'une image de couverture."""
    return [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, timestamp):.3f}",
        "-i", str(video),
        "-frames:v", "1",
        "-vf", f"scale={width}:-2",
        "-q:v", "3",
        str(output),
    ]


def build_concat_command(ffmpeg: str, list_file: str | Path, output: str | Path) -> list[str]:
    """Commande de concaténation (liste de segments)."""
    return [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c", "copy",
        "-movflags", "+faststart",
        str(output),
    ]


def write_concat_file(paths: list[str | Path], target: str | Path) -> Path:
    """Écrit une liste de concat compatible ffmpeg."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for item in paths:
        absolute = str(Path(item).resolve()).replace("'", "'\\''")
        lines.append(f"file '{absolute}'")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def render_clip(
    video: str | Path,
    output: str | Path,
    *,
    start: float,
    end: float,
    settings: Settings,
    subtitles: str | Path | None = None,
    fast: bool = False,
    style=None,
    face_box: object | None = None,
    encoder: str | None = None,
    preset: str | None = None,
    audio_bitrate: str | None = None,
    edit_plan: EditPlan | None = None,
    edit_seek: str | None = None,
) -> Path:
    """Rend un extrait et renvoie le chemin du fichier produit.

    Si ``edit_plan`` est fourni et diffère d'une simple coupe (plusieurs plans
    ou silences resserrés), le rendu passe par ``build_edit_command``. Sinon le
    chemin historique ``build_cut_command`` est conservé à l'identique.
    """
    ffmpeg = resolve_ffmpeg(settings.ffmpeg_binary)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    zoom = 1.0
    crop = "center"
    face_size = 320
    face_position = "bottom-center"
    face_shape = "circle"
    face_margin = 140
    face_layout = "split"
    face_top_ratio = 0.67
    face_border = 0
    content_fit = "cover"
    contrast = None
    saturation = None
    vignette = False
    if style is not None:
        zoom = getattr(style, "zoom", 1.0) or 1.0
        crop = getattr(style, "crop", "center") or "center"
        face_size = getattr(style, "facecam_size", 320) or 320
        face_position = getattr(style, "facecam_position", "bottom-center")
        face_shape = getattr(style, "facecam_shape", "circle")
        face_margin = getattr(style, "facecam_margin", 140)
        face_layout = getattr(style, "facecam_layout", "split")
        face_top_ratio = getattr(style, "facecam_top_ratio", 0.67)
        face_border = int(getattr(style, "facecam_border", 0) or 0)
        content_fit = getattr(style, "content_fit", "cover")
        contrast = getattr(style, "contrast", None)
        saturation = getattr(style, "saturation", None)
        vignette = bool(getattr(style, "vignette", False))

    if edit_plan is not None and edit_plan.needs_edit:
        with_audio = True
        try:
            with_audio = probe(video).has_audio
        except Exception:  # noqa: BLE001 - sonde optionnelle
            with_audio = True
        if edit_seek is None:
            # Les fragments navigateur (.webm) n'ont pas de table de cues fiable.
            edit_seek = "filter" if Path(video).suffix.lower() in {".webm", ".mkv"} else "input"
        command = build_edit_command(
            ffmpeg,
            video,
            output,
            plan=edit_plan,
            clip_start=max(0.0, start),
            width=settings.width,
            height=settings.height,
            aspect=settings.aspect_ratio,
            subtitles=subtitles,
            crop=crop,
            fps=getattr(settings, "fps", 30),
            face_box=face_box,
            face_size=face_size,
            face_position=face_position,
            face_shape=face_shape,
            face_margin=face_margin,
            face_layout=face_layout,
            face_top_ratio=face_top_ratio,
            face_border=face_border,
            content_fit=content_fit,
            logo=settings.logo,
            logo_size=settings.logo_size,
            sharpen=getattr(settings, "sharpen", 0.6),
            enhance=getattr(settings, "enhance", True),
            contrast=contrast,
            saturation=saturation,
            vignette=vignette,
            audio_normalize=getattr(settings, "audio_normalize", True),
            crf=getattr(settings, "crf", 18),
            encoder=encoder or getattr(settings, "encoder", "libx264"),
            preset=preset or getattr(settings, "preset", "medium"),
            audio_bitrate=audio_bitrate or getattr(settings, "audio_bitrate", "192k"),
            max_rate="8M",
            with_audio=with_audio,
            seek=str(edit_seek),
        )
        run(command)
        return output

    command = build_cut_command(
        ffmpeg,
        video,
        output,
        start=start,
        end=end,
        width=settings.width,
        height=settings.height,
        aspect=settings.aspect_ratio,
        subtitles=subtitles,
        fast=fast,
        crop=crop,
        zoom=zoom,
        face_box=face_box,
        face_size=face_size,
        face_position=face_position,
        face_shape=face_shape,
        face_margin=face_margin,
        face_layout=face_layout,
        face_top_ratio=face_top_ratio,
        face_border=face_border,
        content_fit=content_fit,
        logo=settings.logo,
        logo_size=settings.logo_size,
        encoder=encoder or getattr(settings, "encoder", "libx264"),
        preset=preset or getattr(settings, "preset", "medium"),
        audio_bitrate=audio_bitrate or getattr(settings, "audio_bitrate", "192k"),
        audio_normalize=getattr(settings, "audio_normalize", True),
        crf=getattr(settings, "crf", 18),
        fps=getattr(settings, "fps", 30),
        sharpen=getattr(settings, "sharpen", 0.6),
        enhance=getattr(settings, "enhance", True),
        contrast=contrast,
        saturation=saturation,
        vignette=vignette,
    )
    run(command)
    return output


def render_thumbnail(
    video: str | Path,
    output: str | Path,
    *,
    timestamp: float,
    settings: Settings,
) -> Path:
    """Extrait une image de couverture pour un extrait."""
    ffmpeg = resolve_ffmpeg(settings.ffmpeg_binary)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    run(build_thumbnail_command(ffmpeg, video, output, timestamp=timestamp))
    return output


def concat_clips(clips: list[str | Path], output: str | Path, *, settings: Settings) -> Path:
    """Concatène plusieurs extraits déjà rendus en un seul fichier."""
    if not clips:
        raise FFmpegError("Aucun extrait à concaténer.")
    ffmpeg = resolve_ffmpeg(settings.ffmpeg_binary)
    list_file = Path(output).with_suffix(".concat.txt")
    write_concat_file(clips, list_file)
    run(build_concat_command(ffmpeg, list_file, output))
    return Path(output)

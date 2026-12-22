"""Orchestration : transcription -> sélection (agent) -> rendu (ffmpeg) -> rapport."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings
from .editing import EditPlan, build_edit_plan, normalize_camera_mode
from .ffmpeg import FFmpegError, concat_clips, probe, render_clip, render_thumbnail
from .hooks import resolve_hook
from .models import Clip, ClipProposal
from .refinement import apply_refinements
from .selection import heuristic_proposals, validate_proposals
from .styles import ClipStyle, get_style
from .transcript import Transcript, format_timestamp, load_transcript


@dataclass
class Plan:
    """Plan de clipping : les extraits retenus + les métadonnées du traitement."""

    clips: list[Clip] = field(default_factory=list)
    video: str | None = None
    transcript_source: str | None = None
    duration: float = 0.0
    mode: str = "llm"
    model: str | None = None
    chunks: int = 0
    style: str = "default"
    refined: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "video": self.video,
            "transcript": self.transcript_source,
            "duration": round(self.duration, 2),
            "mode": self.mode,
            "model": self.model,
            "chunks": self.chunks,
            "style": self.style,
            "refined": self.refined,
            "warnings": list(self.warnings),
            "clips": [clip.to_dict() for clip in self.clips],
        }


def write_clip_srt(
    transcript: Transcript,
    clip: Clip,
    path: str | Path,
    *,
    absolute: bool = True,
) -> Path:
    """Écrit un SRT pour l'extrait, à incruster par ffmpeg.

    ``absolute=True`` conserve les horodatages de la source : c'est ce qu'attend
    le filtre ``subtitles`` quand la découpe se fait en seek de sortie
    (``-ss`` placé après ``-i``), car les images filtrées portent encore le
    horodatage d'origine. En seek d'entrée, utiliser ``absolute=False``.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    blocks = []
    index = 1
    for segment in transcript.window(clip.start, clip.end):
        if absolute:
            start, end = segment.start, segment.end
        else:
            start = max(0.0, segment.start - clip.start)
            end = min(clip.duration, segment.end - clip.start)
        if end <= start:
            continue
        blocks.append(
            f"{index}\n"
            f"{format_timestamp(start)} --> {format_timestamp(end)}\n"
            f"{segment.text}\n"
        )
        index += 1
    if not blocks:
        blocks.append(
            f"1\n{format_timestamp(clip.start)} --> {format_timestamp(clip.end)}\n{clip.title}\n"
        )
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def _ass_time(seconds: float) -> str:
    """Horodatage ASS ``H:MM:SS.cc``."""
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    rest = seconds % 60
    return f"{hours}:{minutes:02d}:{rest:05.2f}"


def write_clip_ass(*args, **kwargs):
    """Raccourci vers ``clipagent.subtitles.write_clip_ass`` (compatibilité)."""
    from .subtitles import write_clip_ass as _write

    return _write(*args, **kwargs)


def refine_plan(
    plan: Plan,
    transcript: Transcript,
    settings: Settings,
    *,
    instruction: str = "",
    force: bool = False,
) -> Plan:
    """Affine les hooks et les moments forts d'un plan (agent IA + validation pure).

    Ne lève jamais : en cas de clé absente, d'agent indisponible ou de
    propositions invalides, les extraits sont conservés tels quels et un
    avertissement est ajouté au plan. ``force=True`` (commande dédiée) ignore
    l'option ``settings.refine`` mais exige toujours une clé API.
    """
    if not plan.clips or not transcript.segments:
        if force:
            plan.warnings.append(
                "Affinage IA ignoré : aucun extrait ou transcription vide."
            )
        return plan
    if not force and not getattr(settings, "refine", True):
        return plan
    if not settings.api_key:
        plan.warnings.append("Affinage IA ignoré : aucune clé API.")
        return plan

    style = get_style(plan.style or settings.style)
    try:
        from .llm import run_refine_agent

        refinements = run_refine_agent(
            transcript,
            plan.clips,
            settings,
            duration=plan.duration or transcript.duration,
            extra_instruction=instruction or settings.instruction,
        )
    except Exception as exc:  # noqa: BLE001 - l'affinage ne doit jamais casser le pipeline
        plan.warnings.append(
            f"Agent d'affinage indisponible ({exc.__class__.__name__}: {exc}) : "
            "extraits conservés tels quels."
        )
        return plan

    if not refinements:
        plan.warnings.append("L'agent d'affinage n'a proposé aucune modification.")
        return plan

    outcome = apply_refinements(
        plan.clips,
        refinements,
        duration=plan.duration or None,
        min_length=settings.min_clip_seconds,
        max_length=settings.max_clip_seconds,
        segments=list(transcript.segments),
        hook_max_chars=style.hook_max_chars,
    )
    plan.clips = outcome.clips
    plan.warnings.extend(outcome.rejected)
    if outcome.updated:
        plan.refined = True
    return plan


def plan_clips(
    video: str | Path | None,
    transcript: Transcript,
    settings: Settings,
    *,
    instruction: str = "",
    duration: float | None = None,
    use_llm: bool | None = None,
) -> Plan:
    """Sélectionne les extraits : via l'agent LLM, ou en repli heuristique."""
    media_duration = duration or 0.0
    if video and not media_duration:
        try:
            media_duration = probe(video, ffprobe_binary=None).duration
        except (FFmpegError, Exception):  # noqa: BLE001 - la sonde est optionnelle
            media_duration = 0.0
    if not media_duration:
        media_duration = transcript.duration

    plan = Plan(
        video=str(video) if video else None,
        transcript_source=transcript.source,
        duration=media_duration,
        model=settings.model,
        style=get_style(settings.style).name,
    )

    proposals = []
    selection = (getattr(settings, "selection", "auto") or "auto").lower()
    want_llm = settings.api_key if use_llm is None else use_llm
    if selection in {"narrative", "heuristic"}:
        want_llm = False
    if want_llm:
        try:
            from .llm import run_agent_chunked

            proposals, chunks = run_agent_chunked(
                transcript,
                settings,
                duration=media_duration,
                extra_instruction=instruction or settings.instruction,
                max_chunks=settings.max_chunks,
            )
            plan.chunks = chunks
            if not proposals:
                plan.warnings.append("L'agent n'a proposé aucun extrait : sélection sans LLM utilisée.")
        except Exception as exc:  # noqa: BLE001 - on ne doit jamais perdre le pipeline
            plan.warnings.append(f"Agent LLM indisponible ({exc.__class__.__name__}: {exc}) : sélection sans LLM utilisée.")
            proposals = []
    elif not settings.api_key:
        plan.warnings.append("Aucune clé OPENAI_API_KEY : sélection sans LLM.")

    def _validate(items):
        return validate_proposals(
            items,
            duration=media_duration or None,
            min_length=settings.min_clip_seconds,
            max_length=settings.max_clip_seconds,
            limit=settings.num_clips,
            segments=list(transcript.segments),
        )

    llm_used = bool(proposals)
    if llm_used:
        plan.mode = "llm"
        plan.clips = _validate(proposals)
        if plan.clips:
            proposals = []   # sélection LLM valide : pas de repli
        else:
            # Toutes les propositions du LLM sont invalides : on bascule sur le repli
            # au lieu de rendre zéro extrait.
            plan.warnings.append("Aucune proposition LLM valide : sélection sans LLM utilisée.")
            proposals = []

    if not plan.clips:
        plan.mode = "heuristic"
        if selection in {"auto", "narrative"}:
            # Découpage narratif (TextTiling, cf. ClipsAI) : des extraits qui
            # commencent et finissent sur une idée complète, avant le repli
            # par densité de mots qui, lui, découpe au hasard des segments.
            from .narrative import narrative_proposals

            proposals = narrative_proposals(
                transcript.segments,
                min_length=settings.min_clip_seconds,
                max_length=settings.max_clip_seconds,
                limit=settings.num_clips,
            )
            if proposals:
                plan.mode = "narrative"
            else:
                plan.warnings.append(
                    "Transcription trop courte pour un découpage narratif : repli heuristique."
                )
        if not proposals:
            proposals = heuristic_proposals(
                transcript.segments,
                min_length=settings.min_clip_seconds,
                max_length=settings.max_clip_seconds,
                limit=settings.num_clips,
            )
        plan.clips = _validate(proposals)

    if not plan.clips and not transcript.segments and video:
        # Vidéo sans parole : on sélectionne les moments les plus mouvementés.
        from .motion import motion_windows

        windows = motion_windows(
            video,
            count=settings.num_clips,
            window=max(settings.max_clip_seconds, 30.0),
            duration=media_duration or None,
        )
        if windows:
            plan.warnings.append(
                "Aucune parole détectée : les extraits sont sélectionnés sur le mouvement de l'image."
            )
            plan.mode = "visuel"
            plan.clips = validate_proposals(
                [
                    ClipProposal(
                        start=start,
                        end=end,
                        title=f"Moment {index}",
                        reason="Sélection visuelle (mouvement de l'image).",
                        score=round(min(1.0, score * 4), 3),
                        hook="Le plus beau moment de la vidéo",
                    )
                    for index, (start, end, score) in enumerate(windows, start=1)
                ],
                duration=media_duration or None,
                min_length=settings.min_clip_seconds,
                max_length=settings.max_clip_seconds,
                limit=settings.num_clips,
            )
    if plan.mode == "llm" and plan.clips and getattr(settings, "refine", True):
        refine_plan(
            plan,
            transcript,
            settings,
            instruction=instruction or settings.instruction,
        )
    if not plan.clips:
        plan.warnings.append("Aucun extrait valide après validation.")
    return plan


def build_clip_edit_plan(
    clip: Clip,
    transcript: Transcript | None,
    style: ClipStyle,
    settings: Settings,
    *,
    origin: float,
    has_facecam: bool,
) -> EditPlan:
    """Plan de montage d'un extrait (silences + changements de caméra).

    ``origin`` est le début du clip dans le référentiel des segments :
    ``clip.start`` quand la transcription est absolue (VOD), l'offset du
    fragment quand elle est relative au fragment (mode navigateur).
    """
    segments = list(transcript.segments) if transcript is not None else []
    return build_edit_plan(
        duration=clip.duration,
        segments=segments,
        origin=origin,
        style=style,
        camera_mode=getattr(settings, "camera_mode", None),
        tighten=getattr(settings, "tighten_silences", None),
        has_facecam=has_facecam,
        hook_duration=style.hook_duration if getattr(style, "hook_enabled", True) else 0.0,
        fps=getattr(settings, "fps", 30),
    )


def _detect_face(video: Path, duration: float, style=None, *, samples: int = 8, start: float = 0.0):
    """Cherche le visage du streamer (boîte ou région caméra selon le style).

    L'échantillonnage se fait **dans l'extrait** (``start`` → ``start+duration``) :
    chercher au début de la VOD donnerait le visage d'une autre scène et un
    mauvais cadrage.
    """
    try:
        from .facecam import detect_face_in_video, detect_webcam_panel

        box = detect_face_in_video(
            video,
            samples=samples,
            start=max(0.0, start),
            duration=max(10.0, duration),
        )
        if box is None:
            return None
        if style is not None and getattr(style, "facecam_layout", "") == "cam-bottom":
            band_ratio = max(0.2, 1.0 - getattr(style, "facecam_top_ratio", 0.67))
            cam_aspect = min(1.35, 1080.0 / (1920.0 * band_ratio))
            panel = detect_webcam_panel(
                video,
                box,
                samples=min(6, samples),
                start=max(0.0, start),
                duration=max(10.0, duration),
            )
            region = box.camera_region(
                getattr(style, "facecam_region", 1.2), aspect=cam_aspect, panel=panel
            )
        else:
            region = box.padded(0.6).square()
        return region.clamped(box.frame_width, box.frame_height)
    except Exception:  # noqa: BLE001 - la face cam est optionnelle
        return None


def render_plan(
    plan: Plan,
    video: str | Path,
    settings: Settings,
    *,
    transcript: Transcript | None = None,
    output_dir: str | Path | None = None,
    make_concat: bool = True,
    style: ClipStyle | None = None,
) -> Plan:
    """Rend chaque extrait (recadré vertical + sous-titres + hook) et les vignettes."""
    if not video:
        raise ValueError("Une vidéo est nécessaire pour le rendu.")
    out_dir = Path(output_dir or settings.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(video).stem
    style = style or get_style(settings.style)
    plan.style = style.name

    rendered: list[str] = []
    for clip in plan.clips:
        safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in clip.title)[:48].strip("_") or "extrait"
        clip_path = out_dir / f"{stem}_{clip.index:02d}_{safe_title}.mp4"
        ass_path: Path | None = None
        hook_text = ""
        face_box = None
        camera_mode = normalize_camera_mode(getattr(settings, "camera_mode", None), style)
        if style.facecam_enabled and camera_mode != "off" and video:
            face_box = _detect_face(
                Path(video),
                clip.duration,
                style,
                samples=getattr(settings, "facecam_samples", 8),
                start=clip.start,
            )
            if face_box is None:
                plan.warnings.append(f"Visage non détecté pour l'extrait #{clip.index} : rendu sans face cam.")

        edit_plan = build_clip_edit_plan(
            clip,
            transcript,
            style,
            settings,
            origin=clip.start,
            has_facecam=face_box is not None,
        )
        use_edit = edit_plan.needs_edit
        render_face = face_box
        if not use_edit:
            layout = edit_plan.shots[0].layout if edit_plan.shots else "full"
            if layout == "full":
                render_face = None
        if use_edit:
            clip.edit = edit_plan.to_dict()

        if transcript is not None:
            if style.hook_enabled:
                hook_text = resolve_hook(
                    clip,
                    list(transcript.segments),
                    max_chars=style.hook_max_chars,
                    uppercase=style.hook_uppercase,
                )
            if (settings.burn_subtitles and getattr(style, "show_subtitles", True)) or hook_text:
                ass_path = write_clip_ass(
                    transcript,
                    clip,
                    out_dir / f"{stem}_{clip.index:02d}.ass",
                    style,
                    hook_text=hook_text,
                    edit_plan=edit_plan if use_edit else None,
                )
        clip.hook = hook_text
        try:
            render_clip(
                video,
                clip_path,
                start=clip.start,
                end=clip.end,
                settings=settings,
                subtitles=ass_path,
                style=style,
                face_box=render_face,
                edit_plan=edit_plan if use_edit else None,
            )
        except FFmpegError as exc:
            plan.warnings.append(f"Rendu de l'extrait #{clip.index} impossible : {exc}")
            try:
                clip_path.unlink(missing_ok=True)   # fichier vide laissé par ffmpeg
            except OSError:
                pass
            continue
        clip.path = str(clip_path)
        rendered.append(str(clip_path))
        try:
            thumb_at = clip.peak if clip.peak is not None else clip.start + 1.0
            thumb = render_thumbnail(video, out_dir / f"{stem}_{clip.index:02d}.jpg", timestamp=thumb_at, settings=settings)
            clip.thumbnail = str(thumb)
        except FFmpegError:
            pass

    if make_concat and len(rendered) > 1:
        try:
            concat_clips(rendered, out_dir / f"{stem}_best_of.mp4", settings=settings)
        except FFmpegError as exc:
            plan.warnings.append(f"Concaténation impossible : {exc}")
    return plan


def render_plan_remote(
    plan: Plan,
    url: str,
    settings: Settings,
    *,
    transcript: Transcript | None = None,
    output_dir: str | Path | None = None,
    make_concat: bool = True,
    style: ClipStyle | None = None,
    cookies_from_browser: str | None = None,
    padding: float = 2.0,
) -> Plan:
    """Rend les extraits **sans télécharger la VOD complète**.

    Pour chaque extrait, seule la plage utile est téléchargée (yt-dlp fait des
    requêtes HTTP partielles), puis la coupe finale est faite en local.
    Mode « connexion faible ».
    """
    from .download import download_section

    out_dir = Path(output_dir or settings.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(settings.download_dir) / "sections"
    cache_dir.mkdir(parents=True, exist_ok=True)
    style = style or get_style(settings.style)
    plan.style = style.name

    rendered: list[str] = []
    for clip in plan.clips:
        safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in clip.title)[:48].strip("_") or "extrait"
        clip_path = out_dir / f"clip_{clip.index:02d}_{safe_title}.mp4"
        section_start = max(0.0, clip.start - padding)
        section_end = clip.end + padding

        try:
            section_file = download_section(
                url,
                section_start,
                section_end,
                settings=settings,
                out_dir=cache_dir,
                cookies_from_browser=cookies_from_browser,
            )
        except Exception as exc:  # noqa: BLE001
            plan.warnings.append(f"Téléchargement du fragment #{clip.index} impossible : {exc}")
            continue

        # Le fragment téléchargé démarre à section_start : on coupe au bon offset.
        offset = max(0.0, clip.start - section_start)
        edit_plan = build_clip_edit_plan(
            clip,
            transcript,
            style,
            settings,
            origin=offset,
            has_facecam=False,
        )
        use_edit = edit_plan.needs_edit
        if use_edit:
            clip.edit = edit_plan.to_dict()
        ass_path: Path | None = None
        hook_text = ""
        if transcript is not None:
            if style.hook_enabled:
                hook_text = resolve_hook(
                    clip,
                    list(transcript.segments),
                    max_chars=style.hook_max_chars,
                    uppercase=style.hook_uppercase,
                )
            if (settings.burn_subtitles and getattr(style, "show_subtitles", True)) or hook_text:
                ass_path = write_clip_ass(
                    transcript,
                    clip,
                    out_dir / f"clip_{clip.index:02d}.ass",
                    style,
                    absolute=False,   # le fragment démarre à 0
                    hook_text=hook_text,
                    offset=offset,
                    edit_plan=edit_plan if use_edit else None,
                )
        clip.hook = hook_text
        try:
            render_clip(
                section_file,
                clip_path,
                start=offset,
                end=offset + clip.duration,
                settings=settings,
                subtitles=ass_path,
                style=style,
                edit_plan=edit_plan if use_edit else None,
            )
        except FFmpegError as exc:
            plan.warnings.append(f"Rendu de l'extrait #{clip.index} impossible : {exc}")
            continue

        clip.path = str(clip_path)
        rendered.append(str(clip_path))
        try:
            section_file.unlink(missing_ok=True)   # on ne garde que le clip final
        except OSError:
            pass

    if make_concat and len(rendered) > 1:
        try:
            concat_clips(rendered, out_dir / "best_of.mp4", settings=settings)
        except FFmpegError as exc:
            plan.warnings.append(f"Concaténation impossible : {exc}")
    return plan


def save_report(plan: Plan, output_dir: str | Path) -> tuple[Path, Path]:
    """Écrit le rapport JSON et Markdown du plan."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "clips_plan.json"
    json_path.write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# Plan de clipping", ""]
    if plan.video:
        lines.append(f"- **Vidéo** : `{plan.video}`")
    if plan.transcript_source:
        lines.append(f"- **Transcription** : `{plan.transcript_source}`")
    lines.append(f"- **Durée** : {plan.duration:.1f} s")
    lines.append(f"- **Mode de sélection** : {plan.mode}" + (f" ({plan.model})" if plan.model and plan.mode == "llm" else ""))
    if plan.chunks:
        lines.append(f"- **Portions analysées** : {plan.chunks}")
    if plan.refined:
        lines.append("- **Affinage IA** : hooks et moments forts précisés")
    lines.append("")
    if plan.warnings:
        lines += ["## Avertissements", ""] + [f"- {w}" for w in plan.warnings] + [""]
    lines += ["## Extraits", "", "| # | Début | Fin | Durée | Titre | Score | Fichier |", "|---|---|---|---|---|---|---|"]
    for clip in plan.clips:
        lines.append(
            f"| {clip.index} | {format_timestamp(clip.start)} | {format_timestamp(clip.end)} | "
            f"{clip.duration:.1f} s | {clip.title} | {clip.score:.2f} | "
            f"{Path(clip.path).name if clip.path else '—'} |"
        )
    lines.append("")
    for clip in plan.clips:
        if clip.reason:
            lines.append(f"- **{clip.index}. {clip.title}** — {clip.reason}")
    md_path = out_dir / "clips_plan.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


def run_pipeline(
    video: str | Path | None,
    transcript_path: str | Path,
    settings: Settings,
    *,
    instruction: str = "",
    output_dir: str | Path | None = None,
    render: bool = True,
    make_concat: bool = True,
) -> Plan:
    """Chaîne complète : analyse puis rendu."""
    transcript = load_transcript(transcript_path)
    out_dir = Path(output_dir or settings.output_dir)
    plan = plan_clips(video, transcript, settings, instruction=instruction)
    if render and video:
        plan = render_plan(plan, video, settings, transcript=transcript, output_dir=out_dir, make_concat=make_concat)
    save_report(plan, out_dir)
    return plan

"""Orchestration du mode « navigateur » : analyser une VOD sans la télécharger.

Enchaînement
------------
1. storyboard dans le navigateur (images + mesure du mouvement) ;
2. pics de mouvement → fenêtres candidates ;
3. capture **audio seule** de chaque fenêtre → transcription locale (Whisper) ;
4. l'agent LLM choisit les extraits (titre + hook) à partir de ces transcriptions ;
   un second agent IA affine ensuite les bornes du moment fort et les hooks ;
5. capture **audio + vidéo** des seuls extraits retenus → sous-titres (transcription
   du fragment exact) → rendu vertical 1080×1920 par ffmpeg.

Aucun téléchargement de la VOD complète n'est effectué.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .browser import BrowserAnalyzer, BrowserError
from .chat import build_chat_context, extract_chat
from .config import Settings
from .editing import normalize_camera_mode
from .ffmpeg import FFmpegError, concat_clips, render_clip
from .hooks import resolve_hook
from .models import Clip, ClipProposal, Segment
from .pipeline import Plan, build_clip_edit_plan, refine_plan, write_clip_ass
from .selection import validate_proposals
from .styles import ClipStyle, get_style
from .transcript import Transcript


# --- Détection de pics (délégué à clipagent.scoring) -----------------------
from .scoring import Candidate, detect_peaks, score_candidates

__all__ = [
    "BrowserOptions",
    "Candidate",
    "analyze_in_browser",
    "detect_peaks",
    "finalize_from_fragments",
    "score_candidates",
    "transcribe_media",
]


# --- Transcription locale ---------------------------------------------------
def transcribe_media(
    path: str | Path,
    *,
    model_name: str = "tiny",
    language: str | None = None,
    offset: float = 0.0,
    beam_size: int = 5,
    vad: bool = True,
    word_timestamps: bool = False,
) -> list[Segment]:
    """Transcrit un média local (Whisper) et renvoie des segments décalés.

    ``beam_size`` : taille de la recherche (plus haut = plus précis, plus lent).
    ``vad`` : coupe les silences (rapide) ; ``word_timestamps`` : alignement
    au mot (utile pour des sous-titres mot à mot).
    """
    model = _whisper_model(model_name)
    segments, _info = model.transcribe(
        str(path),
        language=language,
        vad_filter=vad,
        beam_size=beam_size,
        word_timestamps=word_timestamps,
    )
    return [
        Segment(index=i, start=s.start + offset, end=s.end + offset, text=s.text.strip())
        for i, s in enumerate(segments, start=1)
        if s.text and s.text.strip()
    ]


_WHISPER_CACHE: dict[str, object] = {}


def _whisper_model(model_name: str):
    if model_name not in _WHISPER_CACHE:
        from faster_whisper import WhisperModel

        _WHISPER_CACHE[model_name] = WhisperModel(model_name, device="cpu", compute_type="int8")
    return _WHISPER_CACHE[model_name]


# --- Pipeline complet -------------------------------------------------------
@dataclass
class BrowserOptions:
    """Réglages du mode navigateur."""

    step: float = 60.0
    candidates: int = 8
    window: float = 80.0
    num_clips: int = 6
    min_clip: float = 45.0
    max_clip: float = 75.0
    whisper_model: str = "tiny"
    language: str | None = None
    channel: str = "msedge"
    headless: bool = True
    style: str | None = None
    padding: float = 1.5
    use_chat: bool = True


def analyze_in_browser(
    url: str,
    settings: Settings,
    options: BrowserOptions | None = None,
    *,
    output_dir: str | Path | None = None,
    instruction: str = "",
) -> Plan:
    """Analyse une VOD dans le navigateur et produit les extraits verticaux."""
    opts = options or BrowserOptions()
    out_dir = Path(output_dir or settings.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    style: ClipStyle = get_style(opts.style or settings.style)
    plan = Plan(model=settings.model, style=style.name)

    with BrowserAnalyzer(url, out_dir=out_dir / "browser", headless=opts.headless, channel=opts.channel) as browser:
        info = browser.open()
        duration = float(info.get("duration") or 0)
        plan.duration = duration
        plan.video = url

        print(f"→ storyboard (1 image / {opts.step:.0f} s)", flush=True)
        samples = browser.storyboard(step=opts.step)

        # Le chat replay est lu dans la page : signal sémantique gratuit pour
        # classer les fenêtres candidates (une vague de messages = moment fort).
        chat_messages: list = []
        if opts.use_chat:
            try:
                chat_messages = extract_chat(browser.page)
                print(f"  chat replay : {len(chat_messages)} message(s) lu(s)", flush=True)
            except Exception as exc:  # noqa: BLE001 - le chat est optionnel
                plan.warnings.append(f"Chat replay illisible ({exc.__class__.__name__}) : ignoré.")

        candidates = score_candidates(
            samples,
            chat_messages,
            count=opts.candidates,
            window=opts.window,
            min_gap=max(90.0, opts.window * 1.2),
        )
        print(
            f"  {len(candidates)} fenêtres candidates : "
            + ", ".join(f"{c.start:.0f}s(score {c.score:.2f})" for c in candidates),
            flush=True,
        )

        # --- Étape 3 : capture des fenêtres candidates ----------------------
        segments: list[Segment] = []
        candidate_spans: list[tuple[float, float]] = []
        for index, candidate in enumerate(candidates, start=1):
            start = max(0.0, candidate.start)
            end = min(duration, candidate.end)
            if end - start < 5:
                continue
            audio_path = work_dir / f"cand_{index:02d}.webm"
            print(f"→ capture candidate #{index} ({start:.0f}→{end:.0f} s)", flush=True)
            try:
                # Audio + vidéo à faible débit : le fragment pourra être réutilisé
                # pour le rendu final si l'extrait retenu est inclus dedans.
                browser.capture(start, end, audio_path, audio_only=False, bitrate=800_000)
            except BrowserError as exc:
                plan.warnings.append(f"Capture audio impossible ({start:.0f} s) : {exc}")
                continue
            candidate_spans.append((start, end))
            try:
                segments.extend(
                    transcribe_media(
                        audio_path,
                        model_name=opts.whisper_model,
                        language=opts.language or (settings.language if settings.language != "fr" else None),
                        offset=start,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                plan.warnings.append(f"Transcription impossible ({start:.0f} s) : {exc}")

        transcript = Transcript(segments=sorted(segments, key=lambda s: s.start), source=url)
        # Le transcript candidat est conservé : la sélection peut être refaite
        # (meilleur modèle, consignes différentes) sans re-capturer la vidéo.
        candidates_path = out_dir / "candidates.srt"
        candidates_path.write_text(transcript.to_srt(), encoding="utf-8")
        spans_path = out_dir / "candidates.json"
        spans_path.write_text(
            json.dumps(
                {
                    "spans": [
                        {"index": index, "start": start, "end": end,
                         "fragment": f"cand_{index:02d}.webm"}
                        for index, (start, end) in enumerate(candidate_spans, start=1)
                    ],
                    "duration": duration,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"  transcript candidat : {candidates_path}", flush=True)
        if not transcript.segments:
            plan.warnings.append(
                "Aucune parole détectée dans la vidéo (ambiance, musique ou piste muette) : "
                "les extraits sont sélectionnés sur le mouvement de l'image."
            )

        # --- Étape 4 : sélection par l'agent -------------------------------
        # Le chat replay donne à l'IA le contexte sémantique de chaque fenêtre
        # (ce que le public a réagi) : les titres et hooks en profitent.
        chat_context = build_chat_context(chat_messages, candidate_spans) if chat_messages else ""
        instruction = instruction or ""
        if chat_context:
            instruction = (
                f"{instruction}\n\n{chat_context}\n\n"
                "Tiens compte de l'activité du chat : une fenêtre très commentée "
                "est généralement un moment fort."
            ).strip()

        proposals = []
        if not transcript.segments:
            # Vidéo sans parole (ambiance, musique, plan fixe) : on retient les
            # fenêtres les plus mouvementées du storyboard.
            proposals = [
                ClipProposal(
                    start=candidate.start,
                    end=candidate.end,
                    title=f"Moment {index}",
                    reason="Sélection visuelle : la vidéo ne contient pas de parole.",
                    score=round(candidate.score, 3),
                    hook="Le plus beau moment de la vidéo",
                )
                for index, candidate in enumerate(candidates, start=1)
            ]
            plan.mode = "browser·visuel"
        else:
            try:
                from .llm import run_agent_chunked

                proposals, chunks = run_agent_chunked(
                    transcript,
                    settings,
                    duration=duration,
                    extra_instruction=instruction,
                    max_chunks=settings.max_chunks,
                )
                plan.chunks = chunks
                plan.mode = "browser+llm"
            except Exception as exc:  # noqa: BLE001
                plan.warnings.append(f"Agent indisponible ({exc}) : sélection par mouvement seule.")
                plan.mode = "browser"

        if not proposals:
            from .selection import heuristic_proposals

            proposals = heuristic_proposals(
                list(transcript.segments),
                min_length=opts.min_clip,
                max_length=opts.max_clip,
                limit=opts.num_clips,
            )

        plan.clips = validate_proposals(
            proposals,
            duration=duration,
            min_length=opts.min_clip,
            max_length=opts.max_clip,
            limit=opts.num_clips,
            segments=list(transcript.segments),
        )
        if plan.mode == "browser+llm" and plan.clips and getattr(settings, "refine", True):
            print("→ affinage IA des hooks et moments forts", flush=True)
            refine_plan(plan, transcript, settings, instruction=instruction)

        # --- Étape 5 : capture finale + rendu ------------------------------
        rendered: list[str] = []
        known_face = None
        for clip in plan.clips:
            # Réutilisation possible d'un fragment déjà capturé (le clip est
            # entièrement contenu dans une fenêtre candidate) : pas de re-capture.
            reusable = None
            for index, (cand_start, cand_end) in enumerate(candidate_spans, start=1):
                if clip.start >= cand_start and clip.end <= cand_end:
                    reusable = (work_dir / f"cand_{index:02d}.webm", cand_start)
                    break

            if reusable is not None:
                fragment, fragment_start = reusable
                offset = clip.start - fragment_start
                print(f"→ extrait #{clip.index} : fragment déjà capturé (offset {offset:.1f} s)", flush=True)
            else:
                start = max(0.0, clip.start - opts.padding)
                end = min(duration, clip.end + opts.padding)
                fragment = work_dir / f"clip_{clip.index:02d}.webm"
                print(f"→ capture finale #{clip.index} ({start:.0f}→{end:.0f} s)", flush=True)
                try:
                    browser.capture(start, end, fragment, audio_only=False)
                except BrowserError as exc:
                    plan.warnings.append(f"Capture de l'extrait #{clip.index} impossible : {exc}")
                    continue
                offset = clip.start - start
            clip_segments = transcribe_media(
                fragment,
                model_name=opts.whisper_model,
                language=opts.language,
            )
            clip_transcript = Transcript(segments=clip_segments, source=str(fragment))

            style_used = style
            face_box = None
            camera_mode = normalize_camera_mode(getattr(settings, "camera_mode", None), style_used)
            if style_used.facecam_enabled and camera_mode != "off":
                face_box = _detect_face(
                    fragment,
                    clip.duration,
                    style_used,
                    samples=getattr(settings, "facecam_samples", 8),
                    start=offset,
                )
                if face_box is not None:
                    known_face = face_box
                elif known_face is not None:
                    face_box = _rescale_face_box(known_face, fragment)
                if face_box is None:
                    plan.warnings.append(f"Visage non détecté pour l'extrait #{clip.index} : rendu sans face cam.")
            edit_plan = build_clip_edit_plan(
                clip,
                clip_transcript,
                style_used,
                settings,
                origin=offset,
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

            hook_text = ""
            if style_used.hook_enabled:
                hook_text = resolve_hook(
                    clip,
                    list(clip_transcript.segments),
                    max_chars=style_used.hook_max_chars,
                    uppercase=style_used.hook_uppercase,
                )
            clip.hook = hook_text

            ass_path = work_dir / f"clip_{clip.index:02d}.ass"
            write_clip_ass(
                clip_transcript,
                clip,
                ass_path,
                style_used,
                absolute=False,
                hook_text=hook_text,
                offset=offset,
                edit_plan=edit_plan if use_edit else None,
            )

            out_path = out_dir / f"clip_{clip.index:02d}_{_safe(clip.title)}.mp4"
            try:
                render_clip(
                    fragment,
                    out_path,
                    start=offset,
                    end=offset + clip.duration,
                    settings=settings,
                    subtitles=ass_path,
                    style=style_used,
                    face_box=render_face,
                    edit_plan=edit_plan if use_edit else None,
                )
            except FFmpegError as exc:
                plan.warnings.append(f"Rendu de l'extrait #{clip.index} impossible : {exc}")
                out_path.unlink(missing_ok=True)   # fichier vide laissé par ffmpeg
                continue
            clip.path = str(out_path)
            rendered.append(str(out_path))
            # Le fragment est conservé : il permet de re-rendre sans re-capturer.
            ass_path.unlink(missing_ok=True)

    if len(rendered) > 1:
        try:
            concat_clips(rendered, out_dir / "best_of.mp4", settings=settings)
        except FFmpegError as exc:
            plan.warnings.append(f"Concaténation impossible : {exc}")

    return plan


def _load_candidate_spans(fragments: Path) -> list[dict]:
    """Charge les fenêtres candidates (candidates.json) si elles existent."""
    for candidate in (fragments / "candidates.json", fragments.parent / "candidates.json"):
        if candidate.exists():
            try:
                # utf-8-sig : tolère le BOM des fichiers écrits par PowerShell
                data = json.loads(candidate.read_text(encoding="utf-8-sig"))
                return list(data.get("spans", []))
            except (OSError, json.JSONDecodeError):
                return []
    return []


def _detect_face(fragment: Path, duration: float, style=None, *, samples: int = 8, start: float = 0.0):
    """Cherche le visage du streamer dans le fragment.

    Selon le style, on renvoie soit la boîte du visage (rendu en cercle), soit
    la **région caméra** élargie (rendu plein cadre en bas, comme sur la vidéo
    de référence). La boîte est toujours bornée sur la frame réelle.
    """
    try:
        from .facecam import detect_face_in_video, detect_webcam_panel

        box = detect_face_in_video(
            fragment,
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
                fragment,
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


def _rescale_face_box(box, fragment: Path):
    """Adapte une boîte caméra connue aux dimensions du fragment courant."""
    from .facecam import FaceBox
    from .ffmpeg import probe

    try:
        info = probe(fragment)
    except Exception:  # noqa: BLE001
        return box
    if not info.width or not info.height or not box.frame_width or not box.frame_height:
        return box
    sx = info.width / box.frame_width
    sy = info.height / box.frame_height
    return FaceBox(
        x=int(box.x * sx),
        y=int(box.y * sy),
        width=max(8, int(box.width * sx)),
        height=max(8, int(box.height * sy)),
        score=box.score,
        frame_width=info.width,
        frame_height=info.height,
    ).clamped(info.width, info.height)


def _fallback_face(fragment: Path, fragments: Path, duration: float, style, samples: int, known_face):
    """Cherche la webcam sur les fragments voisins si l'extrait courant échoue."""
    if known_face is not None:
        return _rescale_face_box(known_face, fragment), known_face
    for sibling in sorted(fragments.glob("*.webm")):
        if sibling == fragment:
            continue
        found = _detect_face(sibling, duration, style, samples=samples)
        if found is not None:
            return _rescale_face_box(found, fragment), found
    return None, None


def _safe(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text)[:48].strip("_") or "extrait"


def finalize_from_fragments(
    plan: Plan,
    fragments_dir: str | Path,
    settings: Settings,
    *,
    transcript: Transcript | None = None,
    output_dir: str | Path | None = None,
    padding: float = 1.5,
    style: ClipStyle | None = None,
    language: str | None = None,
    browser_url: str | None = None,
    whisper_model: str = "small",
) -> Plan:
    """Re-rend les clips à partir des fragments déjà capturés (pas de re-capture).

    Utile pour changer de style, corriger le hook ou les sous-titres sans
    retélécharger quoi que ce soit. Si ``browser_url`` est fourni, les clips
    qui ne sont couverts par aucun fragment existant sont capturés à la
    demande (mode « connexion faible »).
    """
    out_dir = Path(output_dir or settings.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fragments = Path(fragments_dir)
    style = style or get_style(settings.style)
    plan.style = style.name

    rendered: list[str] = []
    spans = _load_candidate_spans(fragments)
    if os.getenv("CLIPAGENT_DEBUG"):
        print(f"[debug] fragments={fragments} spans={len(spans)}", flush=True)

    missing: list[Clip] = []
    known_face = None
    for clip in plan.clips:
        fragment = fragments / f"clip_{clip.index:02d}.webm"
        offset = max(0.0, padding)

        if not fragment.exists() and spans:
            # Le clip peut être contenu dans une fenêtre candidate déjà capturée.
            for span in spans:
                if clip.start >= span["start"] and clip.end <= span["end"]:
                    candidate = fragments / span["fragment"]
                    if candidate.exists():
                        fragment = candidate
                        offset = clip.start - span["start"]
                        break
            if os.getenv("CLIPAGENT_DEBUG"):
                print(f"[debug] clip #{clip.index} {clip.start}-{clip.end} -> {fragment}", flush=True)

        if not fragment.exists():
            alternatives = sorted(fragments.glob(f"clip_{clip.index:02d}.webm"))
            if alternatives:
                fragment = alternatives[0]
            else:
                missing.append(clip)
                continue

        rendered_path, detected = _render_from_fragment(
            clip, fragment, offset, settings, style, fragments, out_dir, language, plan,
            whisper_model=whisper_model, known_face=known_face,
        )
        if detected is not None:
            known_face = detected
        if rendered_path:
            rendered.append(rendered_path)

    # Clips non couverts par un fragment : capture navigateur à la demande.
    if missing and browser_url:
        rendered += _render_missing_with_browser(
            missing, browser_url, settings, style, fragments, out_dir, language, plan,
            whisper_model=whisper_model,
        )
    elif missing:
        for clip in missing:
            plan.warnings.append(
                f"Fragment manquant pour l'extrait #{clip.index} : ajoutez --url pour le capturer."
            )

    if len(rendered) > 1:
        try:
            concat_clips(rendered, out_dir / "best_of.mp4", settings=settings)
        except FFmpegError as exc:
            plan.warnings.append(f"Concaténation impossible : {exc}")
    return plan


def _render_from_fragment(
    clip: Clip,
    fragment: Path,
    offset: float,
    settings: Settings,
    style: ClipStyle,
    fragments: Path,
    out_dir: Path,
    language: str | None,
    plan: Plan,
    whisper_model: str = "small",
    known_face=None,
) -> tuple[str | None, object | None]:
    """Rend un clip depuis un fragment local (sous-titres + accroche + face cam)."""
    try:
        clip_segments = transcribe_media(
            fragment,
            model_name=whisper_model,
            language=language,
        )
    except Exception as exc:  # noqa: BLE001 - le clip reste rendu, sans sous-titres
        plan.warnings.append(
            f"Transcription impossible pour l'extrait #{clip.index} ({fragment.name}) : "
            f"{exc.__class__.__name__}"
        )
        clip_segments = []
    clip_transcript = Transcript(segments=clip_segments, source=str(fragment))

    face_box = None
    detected_face = known_face
    camera_mode = normalize_camera_mode(getattr(settings, "camera_mode", None), style)
    if style.facecam_enabled and camera_mode != "off":
        samples = getattr(settings, "facecam_samples", 8)
        face_box = _detect_face(fragment, clip.duration, style, samples=samples, start=offset)
        if face_box is not None:
            detected_face = face_box
        else:
            face_box, detected_face = _fallback_face(
                fragment, fragments, clip.duration, style, samples, known_face
            )
        if face_box is None:
            plan.warnings.append(f"Visage non détecté pour l'extrait #{clip.index} : rendu sans face cam.")

    edit_plan = build_clip_edit_plan(
        clip,
        clip_transcript,
        style,
        settings,
        origin=offset,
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

    hook_text = ""
    if style.hook_enabled:
        hook_text = resolve_hook(
            clip,
            list(clip_transcript.segments),
            max_chars=style.hook_max_chars,
            uppercase=style.hook_uppercase,
        )
    clip.hook = hook_text

    ass_path = fragments / f"clip_{clip.index:02d}.ass"
    write_clip_ass(
        clip_transcript,
        clip,
        ass_path,
        style,
        absolute=False,
        hook_text=hook_text,
        offset=offset,
        edit_plan=edit_plan if use_edit else None,
    )

    out_path = out_dir / f"clip_{clip.index:02d}_{_safe(clip.title)}.mp4"
    try:
        render_clip(
            fragment,
            out_path,
            start=offset,
            end=offset + clip.duration,
            settings=settings,
            subtitles=ass_path,
            style=style,
            face_box=render_face,
            edit_plan=edit_plan if use_edit else None,
        )
    except FFmpegError as exc:
        plan.warnings.append(f"Rendu de l'extrait #{clip.index} impossible : {exc}")
        out_path.unlink(missing_ok=True)
        return None, detected_face
    clip.path = str(out_path)
    return str(out_path), detected_face


def _render_missing_with_browser(
    clips: list[Clip],
    url: str,
    settings: Settings,
    style: ClipStyle,
    fragments: Path,
    out_dir: Path,
    language: str | None,
    plan: Plan,
    whisper_model: str = "small",
) -> list[str]:
    """Capture et rend les clips qui ne sont couverts par aucun fragment."""
    from .browser import BrowserAnalyzer

    rendered: list[str] = []
    with BrowserAnalyzer(url, out_dir=out_dir / "browser", headless=True, channel="msedge") as browser:
        browser.open()
        for clip in clips:
            start = max(0.0, clip.start - 1.5)
            end = clip.end + 1.5
            fragment = fragments / f"clip_{clip.index:02d}.webm"
            print(f"→ capture du fragment manquant #{clip.index} ({start:.0f}→{end:.0f} s)", flush=True)
            try:
                browser.capture(start, end, fragment, audio_only=False)
            except Exception as exc:  # noqa: BLE001
                plan.warnings.append(f"Capture de l'extrait #{clip.index} impossible : {exc}")
                continue
            path, _detected = _render_from_fragment(
                clip, fragment, clip.start - start, settings, style, fragments, out_dir, language, plan,
                whisper_model=whisper_model,
            )
            if path:
                rendered.append(path)
    return rendered

"""Montage rythmé et changements de caméra : planification **pure** (sans ffmpeg).

Deux responsabilités, volontairement séparées du rendu :

1. **Respiration** : ``plan_silence_cuts`` resserre les silences d'un extrait
   (coupe les blancs trop longs sans toucher à la parole). Le résultat est une
   ``Timeline`` qui sait convertir un temps source en temps de sortie — c'est
   elle qui recale les sous-titres et l'accroche.
2. **Caméra** : ``plan_camera_shots`` découpe l'extrait en plans (``Shot``) et
   choisit pour chacun le cadrage (``full``, ``cam-bottom``, ``pip``, ``split``,
   ``blur``) ainsi qu'un zoom *punch-in* et un point de focus. Les coupes sont
   calées sur les débuts de phrase de la transcription.

Tout est testable sans binaire externe : ``clipagent.ffmpeg`` ne fait que
traduire le plan en graphe de filtres.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from .models import Segment

LAYOUTS = ("full", "cam-bottom", "pip", "split", "blur")
CAMERA_LAYOUTS = ("cam-bottom", "pip", "split", "blur")
CAMERA_MODES = ("static", "auto", "dynamic", "off", "facecam")

# Tolérance (s) pour caler une coupe sur un début de phrase plutôt qu'au hasard.
_CUT_SNAP_TOLERANCE = 1.6
_MIN_PIECE = 0.04


@dataclass(frozen=True)
class Shot:
    """Un plan de l'extrait, en temps **local** (0 = début du clip)."""

    start: float
    end: float
    layout: str = "full"
    zoom: float = 1.0
    focus_x: float = 0.5
    focus_y: float = 0.5

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "duration": round(self.duration, 3),
            "layout": self.layout,
            "zoom": round(float(self.zoom), 3),
            "focus": [round(float(self.focus_x), 3), round(float(self.focus_y), 3)],
        }


@dataclass(frozen=True)
class Timeline:
    """Plages conservées (temps local source) et passage vers le temps de sortie."""

    ranges: tuple[tuple[float, float], ...]
    duration: float
    source_duration: float = 0.0
    removed: float = 0.0

    @classmethod
    def continuous(cls, duration: float) -> "Timeline":
        duration = max(0.0, float(duration))
        ranges = ((0.0, duration),) if duration > 0 else ()
        return cls(ranges=ranges, duration=duration, source_duration=duration, removed=0.0)

    def map_time(self, time: float) -> float:
        """Convertit un temps source local en temps de sortie (monotone)."""
        t = float(time)
        if t <= 0:
            return 0.0
        cursor = 0.0
        for start, end in self.ranges:
            if t <= start:
                return cursor
            if t <= end:
                return cursor + (t - start)
            cursor += end - start
        return self.duration if self.duration else cursor

    def unmap_time(self, time: float) -> float:
        """Convertit un temps de sortie en temps source local (inverse de ``map_time``)."""
        t = max(0.0, float(time))
        cursor = 0.0
        for start, end in self.ranges:
            length = end - start
            if t <= cursor + length:
                return start + (t - cursor)
            cursor += length
        return self.ranges[-1][1] if self.ranges else 0.0

    @property
    def cuts(self) -> int:
        """Nombre de coupures de silence (plages retirées, tête et queue incluses)."""
        if not self.ranges:
            return 0
        cuts = max(0, len(self.ranges) - 1)
        if self.ranges[0][0] > 1e-3:
            cuts += 1
        if self.source_duration > 0 and self.ranges[-1][1] < self.source_duration - 1e-3:
            cuts += 1
        return cuts

    @property
    def is_continuous(self) -> bool:
        """Vrai si aucune plage n'a été retirée."""
        return self.cuts == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ranges": [[round(a, 3), round(b, 3)] for a, b in self.ranges],
            "duration": round(self.duration, 3),
            "source_duration": round(self.source_duration, 3),
            "removed": round(self.removed, 3),
            "cuts": self.cuts,
        }


@dataclass(frozen=True)
class EditPlan:
    """Plan de montage complet d'un extrait (plans + respirations)."""

    shots: tuple[Shot, ...]
    timeline: Timeline
    pieces: tuple[Shot, ...]
    source_duration: float
    output_duration: float
    camera_mode: str = "static"
    tightened: bool = False

    @property
    def needs_edit(self) -> bool:
        """Vrai si le montage diffère d'une simple coupe linéaire (chemin ffmpeg simple)."""
        return bool(self.timeline.cuts > 0 or len(self.shots) > 1 or len(self.pieces) > 1)

    def map_time(self, time: float) -> float:
        return self.timeline.map_time(time)

    def shot_at(self, time: float, *, output: bool = False) -> Shot | None:
        """Plan actif à un instant (source locale, ou sortie si ``output=True``)."""
        moment = self.timeline.unmap_time(time) if output else float(time)
        for shot in self.shots:
            if shot.start <= moment < shot.end:
                return shot
        return self.shots[-1] if self.shots else None

    def layout_at(self, time: float, *, output: bool = False) -> str:
        shot = self.shot_at(time, output=output)
        return shot.layout if shot is not None else "full"

    def layout_changes(self) -> int:
        changes = 0
        previous = None
        for shot in self.shots:
            if previous is not None and shot.layout != previous:
                changes += 1
            previous = shot.layout
        return changes

    @property
    def layouts(self) -> list[str]:
        seen: list[str] = []
        for shot in self.shots:
            if shot.layout not in seen:
                seen.append(shot.layout)
        return seen

    def piece_output_times(self) -> list[tuple[float, float]]:
        """Horodatages de sortie de chaque morceau rendu (pour contrôles/tests)."""
        result: list[tuple[float, float]] = []
        cursor = 0.0
        for piece in self.pieces:
            length = piece.duration
            result.append((round(cursor, 4), round(cursor + length, 4)))
            cursor += length
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "camera_mode": self.camera_mode,
            "tightened": self.tightened,
            "source_duration": round(self.source_duration, 3),
            "output_duration": round(self.output_duration, 3),
            "timeline": self.timeline.to_dict(),
            "shots": [shot.to_dict() for shot in self.shots],
            "pieces": [piece.to_dict() for piece in self.pieces],
            "layout_changes": self.layout_changes(),
        }


def plan_silence_cuts(
    origin: float,
    duration: float,
    segments: Sequence[Segment],
    *,
    min_silence: float = 0.85,
    keep_silence: float = 0.30,
    min_keep: float = 0.25,
) -> Timeline:
    """Retire les blancs trop longs d'un extrait, sans jamais couper la parole.

    ``origin`` est le début du clip dans le référentiel des ``segments``
    (temps absolu de la source en mode local, offset du fragment en mode
    navigateur). Les plages renvoyées sont en temps local ``[0, duration]``.
    """
    duration = max(0.0, float(duration))
    if duration <= 0:
        return Timeline(ranges=(), duration=0.0, source_duration=0.0, removed=0.0)

    speech: list[tuple[float, float]] = []
    for segment in segments:
        start = max(0.0, float(segment.start) - origin)
        end = min(duration, float(segment.end) - origin)
        if end > start:
            speech.append((start, end))
    if not speech:
        return Timeline.continuous(duration)

    speech.sort()
    merged: list[list[float]] = []
    for start, end in speech:
        if merged and start <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    cuts: list[tuple[float, float]] = []
    keep_half = max(0.0, keep_silence) / 2.0
    min_silence = max(0.1, float(min_silence))
    min_keep = max(_MIN_PIECE, float(min_keep))

    # Silence de tête et de queue : on garde une petite amorce, pas plus.
    if merged[0][0] > min_silence:
        cut_start = min(merged[0][0], keep_half)
        cut_end = merged[0][0]
        if cut_end - cut_start > _MIN_PIECE:
            cuts.append((cut_start, cut_end))
    if duration - merged[-1][1] > min_silence:
        gap_start = merged[-1][1]
        cut_end = max(gap_start, duration - keep_half)
        if cut_end - gap_start > _MIN_PIECE:
            cuts.append((gap_start, cut_end))

    # Silences intermédiaires : on ne garde que ``keep_silence`` au total.
    for (_, prev_end), (next_start, _) in zip(merged, merged[1:]):
        gap = next_start - prev_end
        if gap <= min_silence:
            continue
        cut_start = prev_end + min(keep_half, gap / 2)
        cut_end = next_start - min(keep_half, gap / 2)
        if cut_end - cut_start > _MIN_PIECE:
            cuts.append((cut_start, cut_end))

    if not cuts:
        return Timeline.continuous(duration)

    cuts.sort()
    kept: list[tuple[float, float]] = []
    cursor = 0.0
    for cut_start, cut_end in cuts:
        cut_start = max(cursor, min(duration, cut_start))
        cut_end = max(cut_start, min(duration, cut_end))
        if cut_start - cursor > _MIN_PIECE:
            kept.append((round(cursor, 4), round(cut_start, 4)))
        cursor = max(cursor, cut_end)
    if duration - cursor > _MIN_PIECE:
        kept.append((round(cursor, 4), round(duration, 4)))
    if not kept:
        return Timeline.continuous(duration)

    # Fusionne les plages contiguës (deux retraits adjacents).
    merged_kept: list[tuple[float, float]] = []
    for start, end in kept:
        if merged_kept and start <= merged_kept[-1][1] + 1e-3:
            merged_kept[-1] = (merged_kept[-1][0], max(merged_kept[-1][1], end))
        else:
            merged_kept.append((start, end))
    kept = merged_kept

    total = sum(end - start for start, end in kept)
    if total <= _MIN_PIECE:
        return Timeline.continuous(duration)

    # Une seule plage commençant à 0 et couvrant toute la durée : rien coupé.
    if len(kept) == 1 and kept[0][0] <= 1e-3 and kept[0][1] >= duration - 1e-3:
        return Timeline.continuous(duration)

    return Timeline(
        ranges=tuple(kept),
        duration=round(total, 4),
        source_duration=duration,
        removed=round(max(0.0, duration - total), 4),
    )


def _sentence_cuts(segments: Sequence[Segment], origin: float, duration: float) -> list[float]:
    cuts: set[float] = set()
    for segment in segments:
        local = round(float(segment.start) - origin, 2)
        if 0.6 < local < duration - 0.4:
            cuts.add(local)
    return sorted(cuts)


def _pick_cut(
    target: float,
    cuts: Sequence[float],
    *,
    low: float,
    high: float,
    tolerance: float = _CUT_SNAP_TOLERANCE,
) -> float:
    """Coupe cible, recalée sur un début de phrase proche si possible.

    Si aucun début de phrase n'est dans la fenêtre idéale, on prend le plus
    proche **juste à côté** plutôt que de couper au milieu d'un mot : un plan
    qui change au milieu d'une phrase est le défaut le plus visible d'un
    montage automatique.
    """
    if high <= low:
        return max(low, target)
    target = min(max(target, low), high)
    nearby = [cut for cut in cuts if low <= cut <= high and abs(cut - target) <= tolerance]
    if nearby:
        return min(nearby, key=lambda cut: abs(cut - target))
    outside = [cut for cut in cuts if low - 0.8 <= cut <= high + 0.8]
    if outside:
        return min(outside, key=lambda cut: abs(cut - target))
    return target


def _merge_tiny_tail(shots: list[Shot], duration: float, min_tail: float = 1.5) -> list[Shot]:
    """Évite un dernier plan trop court (moins de 1,5 s)."""
    if not shots:
        return [Shot(start=0.0, end=duration)]
    if len(shots) == 1:
        only = shots[0]
        return [
            Shot(
                start=0.0,
                end=duration,
                layout=only.layout,
                zoom=only.zoom,
                focus_x=only.focus_x,
                focus_y=only.focus_y,
            )
        ]
    last = shots[-1]
    if last.duration < min_tail:
        previous = shots[-2]
        shots[-2] = Shot(
            start=previous.start,
            end=duration,
            layout=previous.layout,
            zoom=previous.zoom,
            focus_x=previous.focus_x,
            focus_y=previous.focus_y,
        )
        shots.pop()
    else:
        shots[-1] = Shot(
            start=last.start,
            end=duration,
            layout=last.layout,
            zoom=last.zoom,
            focus_x=last.focus_x,
            focus_y=last.focus_y,
        )
    return shots


def _default_layout(style: Any, has_facecam: bool) -> str:
    """Cadrage caméra du style, ou ``full`` si aucune caméra n'est exploitable."""
    if not has_facecam or style is None or not getattr(style, "facecam_enabled", False):
        return "full"
    layout = str(getattr(style, "facecam_layout", "split") or "split").lower()
    if layout in CAMERA_LAYOUTS:
        return layout
    if layout in {"blurred"}:
        return "blur"
    if layout in {"pip", "circle", "facecam", "cam-pip"}:
        return "pip"
    if layout == "full":
        return "full"
    return "split"


def normalize_camera_mode(camera_mode: str | None, style: Any = None) -> str:
    """Mode de caméra valide (repli sur le style, puis ``static``)."""
    raw = camera_mode
    if raw is None and style is not None:
        raw = getattr(style, "camera_mode", None)
    mode = str(raw or "static").strip().lower()
    if mode in {"auto", "dynamic"}:
        return mode
    if mode in CAMERA_MODES:
        return mode
    return "static"


def plan_camera_shots(
    *,
    duration: float,
    segments: Sequence[Segment] = (),
    origin: float = 0.0,
    style: Any = None,
    camera_mode: str | None = None,
    hook_duration: float | None = None,
    has_facecam: bool = True,
    target_shot: float = 7.5,
    min_shot: float = 3.0,
) -> list[Shot]:
    """Découpe l'extrait en plans avec changements de caméra et punch-ins.

    - ``static`` : un seul plan, cadrage du style (comportement historique) ;
    - ``off`` : un seul plan plein cadre, sans caméra ;
    - ``facecam`` : caméra du streamer sur toute la durée ;
    - ``auto`` / ``dynamic`` : ouvre sur la caméra (accroche) quand elle est
      disponible, puis alterne gros plan punch-in sur le contenu, PiP et retours
      caméra ; les coupes sont calées sur les débuts de phrase ;
    - sans caméra exploitable, ``auto``/``dynamic`` rythment par punch-ins.
    """
    duration = max(0.1, float(duration))
    mode = normalize_camera_mode(camera_mode, style)
    layout = _default_layout(style, has_facecam)
    camera_ready = layout != "full"
    base_zoom = max(1.0, float(getattr(style, "zoom", 1.0) or 1.0))
    target_shot = max(2.0, float(target_shot or 7.5))
    min_shot = max(1.0, min(min_shot, duration / 2.0))
    if mode == "dynamic":
        # Rythme plus serré : plans de ~4 s (2-3 s pour un retour caméra).
        target_shot = min(target_shot, 4.2)
        min_shot = max(1.0, min(min_shot, 2.2, duration / 2.0))
    cuts = _sentence_cuts(segments, origin, duration)

    if mode == "off":
        return [Shot(start=0.0, end=duration, layout="full", zoom=base_zoom)]

    if mode == "facecam":
        if camera_ready:
            return [Shot(start=0.0, end=duration, layout=layout, zoom=1.0)]
        return [Shot(start=0.0, end=duration, layout="full", zoom=base_zoom)]

    if mode == "static":
        return [
            Shot(
                start=0.0,
                end=duration,
                layout=layout if camera_ready else "full",
                zoom=base_zoom,
            )
        ]

    # --- auto / dynamic -----------------------------------------------------
    if duration <= min_shot + 1.0:
        if camera_ready:
            return [Shot(start=0.0, end=duration, layout=layout, zoom=base_zoom)]
        return [Shot(start=0.0, end=duration, layout="full", zoom=max(base_zoom, 1.06))]

    shots: list[Shot] = []
    cursor = 0.0

    if not camera_ready:
        # Pas de caméra : on rythme par punch-in / retour plan large.
        index = 0
        zooms = [
            max(base_zoom + 0.06, 1.06),
            max(base_zoom, 1.0),
            max(base_zoom + 0.09, 1.09),
        ]
        guard = 0
        while cursor < duration - 1e-3 and guard < 64:
            guard += 1
            zoom = zooms[index % len(zooms)]
            remaining = duration - cursor
            if remaining <= target_shot + 1.0:
                shots.append(Shot(start=cursor, end=duration, layout="full", zoom=zoom))
                break
            first_len = 4.0 if mode == "dynamic" else 6.5
            target = cursor + (min(first_len, target_shot) if index == 0 else target_shot)
            high = min(duration - 1.2, target + 2.5)
            cut = _pick_cut(target, cuts, low=cursor + min_shot, high=high)
            cut = max(cursor + 0.5, min(duration, cut))
            if cut >= duration - 0.35:
                shots.append(Shot(start=cursor, end=duration, layout="full", zoom=zoom))
                break
            shots.append(Shot(start=cursor, end=cut, layout="full", zoom=zoom))
            cursor = cut
            index += 1
        return _merge_tiny_tail(shots, duration)

    # Mode auto avec caméra : ouvre sur le visage du streamer (accroche).
    hook_len = float(hook_duration if hook_duration is not None else (getattr(style, "hook_duration", 3.0) or 3.0))
    opening_floor = 2.2 if mode == "dynamic" else 2.6
    opening_extra = 0.2 if mode == "dynamic" else 1.0
    opening_target = min(duration, max(opening_floor, hook_len + opening_extra))
    if opening_target >= duration - 1.2:
        return [Shot(start=0.0, end=duration, layout=layout, zoom=base_zoom)]
    opening_end = _pick_cut(
        opening_target,
        cuts,
        low=min(2.4, opening_target),
        high=min(duration - 1.2, opening_target + 1.4),
    )
    opening_end = max(0.8, min(duration, opening_end))
    shots.append(Shot(start=0.0, end=opening_end, layout=layout, zoom=base_zoom))
    cursor = opening_end

    # Cycle : contenu punch-in -> caméra/PiP -> contenu -> caméra...
    body_index = 0
    guard = 0
    while cursor < duration - 1e-3 and guard < 64:
        guard += 1
        remaining = duration - cursor
        if remaining <= target_shot + 1.0:
            # Dernier plan : retour sur le contenu pour finir sur l'action.
            zoom = max(base_zoom + 0.05, 1.05)
            shots.append(Shot(start=cursor, end=duration, layout="full", zoom=zoom))
            break
        if body_index % 2 == 0:
            desired = target_shot
            cycle = body_index // 2
            zoom = max(base_zoom + 0.07, 1.07) if cycle % 2 == 0 else max(base_zoom + 0.02, 1.02)
            high = min(duration - 1.2, cursor + desired + 2.5)
            cut = _pick_cut(
                cursor + desired,
                cuts,
                low=cursor + min_shot,
                high=high,
            )
            cut = max(cursor + 0.5, min(duration, cut))
            if cut >= duration - 0.35:
                shots.append(Shot(start=cursor, end=duration, layout="full", zoom=zoom))
                break
            shots.append(Shot(start=cursor, end=cut, layout="full", zoom=zoom))
            cursor = cut
        else:
            desired = 2.6 if mode == "dynamic" else 3.8
            cycle = body_index // 2
            high = min(duration - 1.2, cursor + desired + 2.0)
            cut = _pick_cut(
                cursor + desired,
                cuts,
                low=cursor + min_shot,
                high=high,
            )
            cut = max(cursor + 0.5, min(duration, cut))
            cam_layout = "pip" if layout != "pip" and cycle % 2 == 0 else layout
            if cut >= duration - 0.35:
                shots.append(Shot(start=cursor, end=duration, layout=cam_layout, zoom=base_zoom))
                break
            shots.append(Shot(start=cursor, end=cut, layout=cam_layout, zoom=base_zoom))
            cursor = cut
        body_index += 1
    return _merge_tiny_tail(shots, duration)


def quantize_timeline(timeline: Timeline, fps: int = 30, *, source_duration: float | None = None) -> Timeline:
    """Aligne les plages conservées sur la grille d'images.

    Un rendu multi-plans concatène des morceaux vidéo **et** audio : si chaque
    morceau dure un nombre entier d'images, le son et l'image restent synchro
    et les sous-titres (recalés sur ``Timeline.map_time``) ne dérivent pas.
    Les bornes sont arrondies **vers l'extérieur** pour ne jamais couper un mot.
    """
    fps = max(1, int(fps or 30))
    source = max(0.0, float(source_duration if source_duration is not None else timeline.source_duration))
    frame = 1.0 / fps
    if timeline.is_continuous:
        duration = round(max(frame, source or timeline.duration) * fps) / fps
        return Timeline.continuous(duration)

    ranges: list[tuple[float, float]] = []
    for start, end in timeline.ranges:
        q_start = math.floor(max(0.0, start) * fps + 1e-6) / fps
        q_end = math.ceil(max(0.0, end) * fps - 1e-6) / fps
        if source > 0:
            q_end = min(source, q_end)
        if q_end - q_start < frame:
            q_end = q_start + frame
        if source > 0:
            q_start = min(q_start, max(0.0, source - frame))
            q_end = min(source, max(q_end, q_start + frame))
        if ranges and q_start <= ranges[-1][1] + 1e-9:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], q_end))
        else:
            ranges.append((q_start, q_end))
    total = sum(end - start for start, end in ranges)
    if not ranges or total <= 0:
        return Timeline.continuous(round(max(frame, source or timeline.duration) * fps) / fps)
    return Timeline(
        ranges=tuple(ranges),
        duration=round(total, 6),
        source_duration=round(source, 6),
        removed=round(max(0.0, source - total), 6),
    )


def quantize_shots(shots: Sequence[Shot], duration: float, fps: int = 30) -> list[Shot]:
    """Aligne les bornes des plans sur la grille d'images (concat sans dérive)."""
    fps = max(1, int(fps or 30))
    frame = 1.0 / fps
    total = round(max(frame, float(duration)) * fps) / fps
    if not shots:
        return [Shot(start=0.0, end=total)]
    result: list[Shot] = []
    cursor = 0.0
    for shot in shots:
        end = min(total, round(shot.end * fps) / fps)
        if end - cursor < frame:
            end = min(total, cursor + frame)
        if end <= cursor + 1e-9:
            continue
        result.append(
            Shot(
                start=cursor,
                end=end,
                layout=shot.layout,
                zoom=shot.zoom,
                focus_x=shot.focus_x,
                focus_y=shot.focus_y,
            )
        )
        cursor = end
    if not result:
        return [Shot(start=0.0, end=total)]
    if cursor < total - 1e-9:
        last = result[-1]
        result[-1] = Shot(
            start=last.start,
            end=total,
            layout=last.layout,
            zoom=last.zoom,
            focus_x=last.focus_x,
            focus_y=last.focus_y,
        )
    return result


def build_render_pieces(shots: Sequence[Shot], timeline: Timeline) -> list[Shot]:
    """Croise les plans et les plages conservées : morceaux réellement rendus."""
    pieces: list[Shot] = []
    for shot in shots:
        for range_start, range_end in timeline.ranges:
            start = max(shot.start, range_start)
            end = min(shot.end, range_end)
            if end - start <= _MIN_PIECE:
                continue
            pieces.append(
                Shot(
                    start=round(start, 6),
                    end=round(end, 6),
                    layout=shot.layout,
                    zoom=shot.zoom,
                    focus_x=shot.focus_x,
                    focus_y=shot.focus_y,
                )
            )
    pieces.sort(key=lambda piece: piece.start)
    return pieces


def build_edit_plan(
    *,
    duration: float,
    segments: Sequence[Segment] = (),
    origin: float = 0.0,
    style: Any = None,
    camera_mode: str | None = None,
    tighten: bool | None = None,
    has_facecam: bool = True,
    hook_duration: float | None = None,
    min_silence: float = 0.85,
    keep_silence: float = 0.30,
    fps: int = 30,
) -> EditPlan:
    """Construit le plan de montage d'un extrait (silences + caméra).

    ``fps`` aligne toutes les bornes (plans, plages, morceaux) sur la grille
    d'images : le rendu concatène des morceaux vidéo et audio de durée
    identique, donc pas de dérive son/image sur les extraits longs.
    """
    duration = max(0.1, float(duration))
    fps = max(1, int(fps or 30))
    frame = 1.0 / fps
    # Durée source arrondie à l'image : la dernière image ne peut pas être
    # inventée, et un plan doit durer au moins une image.
    frame_duration = max(frame, round(duration * fps) / fps)
    mode = normalize_camera_mode(camera_mode, style)
    if tighten is None:
        tighten_enabled = bool(getattr(style, "tighten_silences", False)) if style is not None else False
    else:
        tighten_enabled = bool(tighten)

    if tighten_enabled:
        timeline = plan_silence_cuts(
            origin,
            frame_duration,
            segments,
            min_silence=min_silence,
            keep_silence=keep_silence,
        )
    else:
        timeline = Timeline.continuous(frame_duration)
    timeline = quantize_timeline(timeline, fps, source_duration=frame_duration)

    shots = plan_camera_shots(
        duration=frame_duration,
        segments=segments,
        origin=origin,
        style=style,
        camera_mode=mode,
        hook_duration=hook_duration,
        has_facecam=has_facecam,
    )
    shots = quantize_shots(shots, frame_duration, fps)
    pieces = build_render_pieces(shots, timeline)
    if not pieces:
        pieces = [Shot(start=0.0, end=frame_duration, layout="full")]
        timeline = Timeline.continuous(frame_duration)
    return EditPlan(
        shots=tuple(shots),
        timeline=timeline,
        pieces=tuple(pieces),
        source_duration=frame_duration,
        output_duration=round(timeline.duration, 4),
        camera_mode=mode,
        tightened=bool(tighten_enabled and not timeline.is_continuous),
    )


def edit_summary(plan: EditPlan) -> str:
    """Résumé court pour les rapports et la console."""
    parts = [
        f"{len(plan.pieces)} plan(s)",
        f"caméra: {', '.join(plan.layouts) or 'full'}",
        f"{plan.layout_changes()} changement(s) de cadrage",
    ]
    if plan.tightened:
        parts.append(f"silences resserrés (-{plan.timeline.removed:.1f} s)")
    return " · ".join(parts)

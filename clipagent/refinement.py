"""Affinage des extraits : hooks et moments forts (logique pure, sans réseau).

L'agent IA d'affinage (``clipagent.llm.run_refine_agent``) ne fait que
*proposer* des bornes plus précises, un pic, un hook et un titre. Ce module
reste le garde-fou : bornes, durée, dérive par rapport à l'extrait d'origine,
chevauchement entre extraits, pic dans l'extrait et hook nettoyé sont validés
avant toute application. Un refus partiel garde l'extrait d'origine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from .hooks import clean_hook
from .models import Clip, Segment
from .selection import overlap_ratio, snap_to_sentence_boundaries


@dataclass
class ClipRefinement:
    """Proposition d'affinage pour un extrait (``index`` commence à 1)."""

    index: int
    start: float | None = None
    end: float | None = None
    hook: str = ""
    title: str = ""
    reason: str = ""
    score: float | None = None
    peak: float | None = None


@dataclass
class RefinementOutcome:
    """Extraits après validation des propositions d'affinage."""

    clips: list[Clip] = field(default_factory=list)
    updated: int = 0
    rejected: list[str] = field(default_factory=list)


def _finite(value: float | None) -> bool:
    if value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def sanitize_hook(text: str, *, max_chars: int = 52) -> str:
    """Nettoie un hook sans le mettre en capitales (le style le fera au rendu)."""
    return clean_hook(str(text or ""), max_chars=max_chars, uppercase=False)


def validate_refined_bounds(
    original_start: float,
    original_end: float,
    start: float | None,
    end: float | None,
    *,
    duration: float | None = None,
    min_length: float = 20.0,
    max_length: float = 90.0,
    segments: list[Segment] | None = None,
    max_drift: float = 0.5,
) -> tuple[float, float, str | None]:
    """Valide des bornes affinées.

    Retourne ``(start, end, erreur)`` : en cas d'erreur, les bornes d'origine
    sont renvoyées (l'appelant n'applique alors pas le changement).
    ``max_drift`` est la part minimale de l'extrait d'origine qui doit rester
    couverte : l'affinage précise un moment, il ne le remplace pas.
    """
    new_start = original_start if start is None else float(start)
    new_end = original_end if end is None else float(end)
    if not (math.isfinite(new_start) and math.isfinite(new_end)):
        return original_start, original_end, "bornes non finies"
    if new_end <= new_start:
        return original_start, original_end, "fin doit être après début"
    if duration is not None and duration > 0:
        new_start = max(0.0, min(new_start, duration))
        new_end = max(0.0, min(new_end, duration))
    if new_end <= new_start:
        return original_start, original_end, "bornes hors de la vidéo"
    if segments:
        snapped_start, snapped_end = snap_to_sentence_boundaries(new_start, new_end, segments)
        if snapped_end > snapped_start:
            new_start, new_end = snapped_start, snapped_end
    length = new_end - new_start
    if length < min_length - 1e-6:
        return (
            original_start,
            original_end,
            f"durée trop courte ({length:.1f} s < {min_length:.0f} s)",
        )
    if length > max_length + 1e-6:
        return (
            original_start,
            original_end,
            f"durée trop longue ({length:.1f} s > {max_length:.0f} s)",
        )
    if overlap_ratio(new_start, new_end, original_start, original_end) < max_drift:
        return original_start, original_end, "trop éloigné du moment d'origine"
    return round(new_start, 3), round(new_end, 3), None


def apply_refinements(
    clips: list[Clip],
    refinements: list[ClipRefinement],
    *,
    duration: float | None = None,
    min_length: float = 20.0,
    max_length: float = 90.0,
    segments: list[Segment] | None = None,
    hook_max_chars: int = 52,
    max_drift: float = 0.5,
    overlap_threshold: float = 0.35,
) -> RefinementOutcome:
    """Applique les affinages valides aux extraits (copies, sans mutation)."""
    working = [replace(clip, tags=list(clip.tags)) for clip in clips]
    by_index = {clip.index: clip for clip in working}
    updated = 0
    rejected: list[str] = []

    for refinement in sorted(refinements, key=lambda item: int(item.index)):
        clip = by_index.get(int(refinement.index))
        if clip is None:
            rejected.append(f"Affinage : extrait #{refinement.index} inconnu.")
            continue
        changed = False

        # --- Bornes du moment fort ----------------------------------------
        if refinement.start is not None or refinement.end is not None:
            new_start, new_end, error = validate_refined_bounds(
                clip.start,
                clip.end,
                refinement.start,
                refinement.end,
                duration=duration,
                min_length=min_length,
                max_length=max_length,
                segments=segments,
                max_drift=max_drift,
            )
            if error:
                rejected.append(f"Affinage #{clip.index} : bornes rejetées ({error}).")
            else:
                conflict = next(
                    (
                        other.index
                        for other in working
                        if other is not clip
                        and overlap_ratio(new_start, new_end, other.start, other.end)
                        >= overlap_threshold
                    ),
                    None,
                )
                if conflict is not None:
                    rejected.append(
                        f"Affinage #{clip.index} : bornes rejetées "
                        f"(chevauche l'extrait #{conflict})."
                    )
                elif (
                    abs(new_start - clip.start) > 1e-6
                    or abs(new_end - clip.end) > 1e-6
                ):
                    clip.start, clip.end = new_start, new_end
                    changed = True

        # --- Hook ----------------------------------------------------------
        if refinement.hook and str(refinement.hook).strip():
            hook = sanitize_hook(refinement.hook, max_chars=hook_max_chars)
            if hook:
                if hook != clip.hook:
                    clip.hook = hook
                    changed = True
            else:
                rejected.append(f"Affinage #{clip.index} : hook vide ignoré.")

        # --- Titre / raison / score ---------------------------------------
        if refinement.title and str(refinement.title).strip():
            title = str(refinement.title).strip()[:120]
            if title != clip.title:
                clip.title = title
                changed = True
        if refinement.reason and str(refinement.reason).strip():
            reason = str(refinement.reason).strip()[:400]
            if reason != clip.reason:
                clip.reason = reason
                changed = True
        if refinement.score is not None:
            if not _finite(refinement.score):
                rejected.append(f"Affinage #{clip.index} : score ignoré (invalide).")
            else:
                score = max(0.0, min(1.0, round(float(refinement.score), 3)))
                if abs(score - float(clip.score)) > 1e-6:
                    clip.score = score
                    changed = True

        # --- Pic (instant le plus fort) -----------------------------------
        if refinement.peak is not None:
            if not _finite(refinement.peak) or not (
                clip.start - 1e-6 <= float(refinement.peak) <= clip.end + 1e-6
            ):
                rejected.append(
                    f"Affinage #{clip.index} : pic rejeté (hors de l'extrait)."
                )
            else:
                peak = round(float(refinement.peak), 3)
                if clip.peak is None or abs(peak - float(clip.peak)) > 1e-6:
                    clip.peak = peak
                    changed = True

        if changed:
            updated += 1

    return RefinementOutcome(clips=working, updated=updated, rejected=rejected)

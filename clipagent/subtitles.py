"""Génération des fichiers de sous-titres ASS (sous-titres + accroche).

Un fichier ASS porte **deux styles** : celui des sous-titres et celui de
l'accroche TikTok (police, taille, position, contour et fond propres). Le
rendu passe par libass, qui assure aussi la mise en forme (shaping) des
caractères arabes.

Deux référentiels de temps coexistent :
- ``absolute=True``  : les temps du transcript sont ceux de la SOURCE (rendu sur
  le fichier complet, seek de sortie) ;
- ``absolute=False`` : les temps du transcript sont ceux du FRAGMENT téléchargé
  (début du fragment = ``offset``), le clip occupant ``[offset, offset+durée]``.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .hooks import _is_rtl, hook_lines, strongest_word_index
from .models import Clip
from .styles import _ass_color
from .transcript import Transcript


def _hook_payload_line(
    line: str,
    prefix: str,
    *,
    highlight: int | None = None,
    accent_ass: str = "",
    base_ass: str = "",
) -> str:
    """Formate une ligne d'accroche, avec mise en couleur optionnelle d'un mot."""
    if highlight is None:
        return f"{{{prefix}}}{_escape_ass(line)}"
    words = str(line).split()
    rendered: list[str] = []
    for index, word in enumerate(words):
        safe = _escape_ass(word)
        if index == highlight:
            rendered.append(f"{{\\c{accent_ass}&}}{safe}{{\\c{base_ass}&}}")
        else:
            rendered.append(safe)
    return f"{{{prefix}}}{' '.join(rendered)}"


def _ass_time(seconds: float) -> str:
    """Horodatage ASS ``H:MM:SS.cc``."""
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    rest = seconds % 60
    return f"{hours}:{minutes:02d}:{rest:05.2f}"


def _escape_ass(text: str) -> str:
    """Neutralise les caractères spéciaux ASS dans le texte parlé."""
    return str(text).replace("{", "(").replace("}", ")")


def _split_word_groups(text: str, *, max_words: int = 3, max_chars: int = 24) -> list[list[str]]:
    """Découpe un texte en groupes courts (2-4 mots) adaptés à la lecture 9:16."""
    words = [w for w in str(text).split() if w]
    if not words:
        return []
    limit = max(1, int(max_words))
    groups: list[list[str]] = []
    current: list[str] = []
    for word in words:
        projected = sum(len(w) for w in current) + len(current) + len(word)
        if current and (
            len(current) >= limit
            or projected > max_chars
            or current[-1][-1:] in ".?!,;:"
        ):
            groups.append(current)
            current = []
        current.append(word)
    if current:
        groups.append(current)
    return groups


def _allocate_spans(items: list[str], start: float, end: float) -> list[tuple[float, float]]:
    """Répartit [start, end] proportionnellement au poids de chaque élément."""
    total = max(0.0, end - start)
    if not items or total <= 0:
        return []
    weights = [max(2, len(item)) for item in items]
    weight_sum = sum(weights)
    spans: list[tuple[float, float]] = []
    cursor = start
    for idx, weight in enumerate(weights):
        if idx == len(weights) - 1:
            nxt = end
        else:
            nxt = min(end, cursor + total * (weight / weight_sum))
        if nxt > cursor:
            spans.append((cursor, nxt))
        else:
            spans.append((cursor, cursor))
        cursor = nxt
    return spans


def subtitle_margin_for_layout(style, layout: str, *, canvas_height: int = 1920) -> int:
    """Marge basse des sous-titres selon le cadrage du plan.

    - ``cam-bottom`` / ``split`` / ``blur`` : les sous-titres remontent au-dessus
      du bandeau caméra (sinon ils passent dessous) ;
    - ``pip`` : si le visage est centré en bas, même contrainte ; s'il est dans
      un coin, la marge normale du style suffit ;
    - ``full`` : marge normale du style (jamais collée au bord bas).
    """
    base = int(style.subtitle.margin_v)
    top_ratio = float(getattr(style, "facecam_top_ratio", 0.67) or 0.67)
    band_margin = int(canvas_height * (1 - top_ratio)) + 30
    if layout in {"cam-bottom", "split", "blur", "blurred"}:
        return band_margin
    if layout in {"pip", "circle", "cam-pip"}:
        position = str(getattr(style, "facecam_position", "bottom-center") or "bottom-center")
        if position == "bottom-center":
            return band_margin
        return max(base, 200)
    return max(base, 200)


def _position_tag(style, layout: str | None, *, canvas_height: int = 1920) -> str:
    """Tag ASS qui repositionne les sous-titres pour un cadrage donné."""
    if layout is None:
        return ""
    margin = subtitle_margin_for_layout(style, layout, canvas_height=canvas_height)
    alignment = int(getattr(style.subtitle, "alignment", 2) or 2)
    if alignment != 2:
        return ""
    return f"\\an2\\pos(540,{canvas_height - margin})"


def _build_segment_events(
    text: str,
    start: float,
    end: float,
    style,
    *,
    position_for=None,
) -> list[str]:
    """Génère les événements ASS d'un segment selon le mode du style.

    ``position_for(time)`` (optionnel) renvoie le tag de positionnement du plan
    actif à un instant donné (changements de caméra d'un montage multi-plans).
    """
    caption_mode = getattr(style, "caption_mode", "segment")
    is_rtl = (style.is_rtl() if hasattr(style, "is_rtl") else False) or _is_rtl(text)
    if style.subtitle.uppercase and not is_rtl:
        text = text.upper()

    def tag_for(moment: float) -> str:
        if position_for is None:
            return ""
        tag = str(position_for(moment) or "")
        return f"{{{tag}}}" if tag else ""

    # En RTL (arabe…) ou en mode segment classique : un événement par segment.
    if is_rtl or caption_mode == "segment":
        payload = _escape_ass(text).replace("\n", "\\N")
        return [
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Sub,,0,0,0,,"
            f"{tag_for((start + end) / 2.0)}{payload}"
        ]

    words_per_cue = max(1, int(getattr(style, "words_per_cue", 3) or 3))
    groups = _split_word_groups(text, max_words=words_per_cue)
    if not groups:
        return []

    group_texts = [" ".join(g) for g in groups]
    group_spans = _allocate_spans(group_texts, start, end)
    pop_anim = bool(getattr(style, "pop_animation", False))
    events: list[str] = []

    if caption_mode == "pop":
        anim = r"{\fscx92\fscy92\t(0,85,\fscx104\fscy104)\t(85,155,\fscx100\fscy100)}" if pop_anim else ""
        for g_text, (g_start, g_end) in zip(group_texts, group_spans):
            if g_end <= g_start:
                continue
            events.append(
                f"Dialogue: 0,{_ass_time(g_start)},{_ass_time(g_end)},Sub,,0,0,0,,"
                f"{tag_for((g_start + g_end) / 2.0)}{anim}{_escape_ass(g_text)}"
            )
        return events

    # Mode karaoke : mot actif surligné en couleur d'accentuation + léger zoom.
    # On restaure explicitement la couleur et l'échelle de base (un ``\r``
    # remettrait aussi la position du style et casserait le repositionnement
    # par plan des montages multi-caméras).
    hl_ass = _ass_color(getattr(style, "highlight_color", "#FFE600"))
    base_ass = _ass_color(style.subtitle.primary)
    reset = f"\\c{base_ass}&" + (r"\fscx100\fscy100" if pop_anim else "")
    for words, (g_start, g_end) in zip(groups, group_spans):
        if g_end <= g_start:
            continue
        word_spans = _allocate_spans(words, g_start, g_end)
        for idx, (w_start, w_end) in enumerate(word_spans):
            if w_end <= w_start:
                continue
            rendered_words = []
            for j, word in enumerate(words):
                safe = _escape_ass(word)
                if j == idx:
                    scale = r"\fscx108\fscy108" if pop_anim else ""
                    rendered_words.append(f"{{\\c{hl_ass}&{scale}}}{safe}{{{reset}}}")
                else:
                    rendered_words.append(safe)
            prefix = r"{\fscx94\fscy94\t(0,70,\fscx100\fscy100)}" if (pop_anim and idx == 0) else ""
            events.append(
                f"Dialogue: 0,{_ass_time(w_start)},{_ass_time(w_end)},Sub,,0,0,0,,"
                f"{tag_for((w_start + w_end) / 2.0)}{prefix}{' '.join(rendered_words)}"
            )
    return events


def subtitle_style_line(style, *, canvas_height: int = 1920) -> str:
    """Ligne de style ASS des sous-titres.

    Quand la face cam est active, les sous-titres remontent au-dessus du
    bandeau du visage (sinon ils passent dessous).
    """
    subtitle = style.subtitle
    if getattr(style, "facecam_enabled", False):
        bottom = int(canvas_height * (1 - getattr(style, "facecam_top_ratio", 0.67)))
        subtitle = replace(subtitle, margin_v=bottom + 30)
    return subtitle.to_ass_style("Sub")


def write_clip_ass(
    transcript: Transcript,
    clip: Clip,
    path: str | Path,
    style,
    *,
    absolute: bool = True,
    hook_text: str = "",
    offset: float = 0.0,
    timeline=None,
    edit_plan=None,
) -> Path:
    """Écrit le fichier ASS d'un extrait (sous-titres + accroche).

    ``timeline`` (``editing.Timeline``) ou ``edit_plan`` (``editing.EditPlan``)
    recal(e)nt les événements et l'accroche sur le **temps de sortie** du montage
    (0 = première image du clip rendu, après coupes de silences et changements
    de plans). Avec ``edit_plan``, chaque sous-titre est aussi repositionné selon
    le cadrage du plan actif (plein cadre vs bandeau caméra). Sans l'un ni
    l'autre, le référentiel historique (source absolue ou fragment) est conservé
    tel quel.
    """
    if edit_plan is not None:
        timeline = edit_plan.timeline
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        subtitle_style_line(style),
        style.hook_style.to_ass_style("Hook"),
    ]
    hook_box_color = getattr(style, "hook_box_color", None)
    if hook_box_color:
        box_style = replace(
            style.hook_style,
            border_style=3,
            primary=hook_box_color,
            outline=hook_box_color,
            back=hook_box_color,
            outline_width=18,
            shadow=0,
        )
        header.append(box_style.to_ass_style("HookBox"))
    header += [
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    if absolute:
        win_start, win_end = clip.start, clip.end
    else:
        win_start, win_end = offset, offset + clip.duration
    reference_start = clip.start if absolute else offset

    events: list[str] = []

    def layout_position(moment: float) -> str:
        layout = edit_plan.layout_at(moment, output=True)
        return _position_tag(style, layout)

    position_for = layout_position if edit_plan is not None else None

    if getattr(style, "show_subtitles", True):
        for segment in transcript.window(win_start, win_end):
            if absolute:
                start, end = segment.start, segment.end
            else:
                start = max(0.0, segment.start)
                end = min(offset + clip.duration, segment.end)
            if timeline is not None:
                # Temps local source (0 = début du clip) → temps de sortie.
                local_start = max(0.0, start - reference_start)
                local_end = max(0.0, end - reference_start)
                start = timeline.map_time(local_start)
                end = timeline.map_time(local_end)
            if end <= start:
                continue
            events.extend(
                _build_segment_events(
                    segment.text, start, end, style, position_for=position_for
                )
            )

    if hook_text:
        lines = hook_lines(hook_text, max_chars_per_line=max(18, style.hook_max_chars // 2))
        # Auto-cale : une ligne trop longue réduirait la police pour tenir dans la largeur.
        longest = max((len(line) for line in lines), default=0)
        reference = max(18, style.hook_max_chars // 2)
        font_size = style.hook_style.size
        if longest > reference:
            font_size = max(40, int(style.hook_style.size * reference / longest))
        anim = (
            r"\fad(80,140)\fscx92\fscy92\t(0,140,\fscx100\fscy100)"
            if getattr(style, "hook_animation", False)
            else ""
        )
        # Emphase : un seul mot mis en couleur, seulement sur une accroche
        # assez longue (≥ 3 mots) pour ne pas casser les hooks courts.
        emphasis = None
        accent_ass = ""
        base_ass = _ass_color(style.hook_style.primary)
        if getattr(style, "hook_emphasis", False) and getattr(style, "hook_accent_color", None):
            if len(" ".join(lines).split()) >= 3:
                emphasis = strongest_word_index(lines)
                accent_ass = _ass_color(style.hook_accent_color)
        formatted = []
        for idx, line in enumerate(lines):
            prefix = f"{anim}\\fs{font_size}" if idx == 0 else f"\\fs{font_size}"
            highlight = None
            if emphasis is not None and emphasis[0] == idx:
                highlight = emphasis[1]
            formatted.append(
                _hook_payload_line(
                    line,
                    prefix,
                    highlight=highlight,
                    accent_ass=accent_ass,
                    base_ass=base_ass,
                )
            )
        payload = "\\N".join(formatted)
        # L'accroche démarre au début du clip rendu (0 s en montage, ou début
        # de coupe dans le référentiel historique).
        if timeline is not None:
            hook_start = 0.0
            hook_end = min(
                style.hook_duration,
                timeline.duration if timeline.duration > 0 else clip.duration,
            )
        else:
            hook_start = clip.start if absolute else offset
            hook_end = hook_start + style.hook_duration
        if hook_box_color:
            # Boîte pleine derrière un texte blanc détouré (exactement comme StreamLadder).
            box_formatted = []
            for idx, line in enumerate(lines):
                prefix = f"{anim}\\1a&HFF&\\fs{font_size}" if idx == 0 else f"\\1a&HFF&\\fs{font_size}"
                box_formatted.append(f"{{{prefix}}}{_escape_ass(line)}")
            box_payload = "\\N".join(box_formatted)
            events.append(
                f"Dialogue: 1,{_ass_time(hook_start)},{_ass_time(hook_end)},"
                f"HookBox,,0,0,0,,{box_payload}"
            )
            events.append(
                f"Dialogue: 2,{_ass_time(hook_start)},{_ass_time(hook_end)},"
                f"Hook,,0,0,0,,{payload}"
            )
        else:
            events.append(
                f"Dialogue: 1,{_ass_time(hook_start)},{_ass_time(hook_end)},"
                f"Hook,,0,0,0,,{payload}"
            )

    if not events and getattr(style, "show_subtitles", True):
        if timeline is not None:
            fallback_start = 0.0
            fallback_end = timeline.duration if timeline.duration > 0 else clip.duration
        else:
            fallback_start = clip.start if absolute else offset
            fallback_end = fallback_start + clip.duration
        events.append(
            f"Dialogue: 0,{_ass_time(fallback_start)},"
            f"{_ass_time(fallback_end)},Sub,,0,0,0,,{_escape_ass(clip.title)}"
        )

    path.write_text("\n".join(header + events) + "\n", encoding="utf-8")
    return path

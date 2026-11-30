"""Tests de l'édit « paroles » (`scripts/lyric_edit.py`).

Logique pure uniquement : cadence des mots, pose des plans, ASS, commande
ffmpeg. Aucun binaire externe, aucun réseau, aucun audio.
"""

from __future__ import annotations

import pytest

from scripts import lyric_edit as edit

SRC = "source.mp4"


def word(text: str, start: float, end: float = 0.0) -> edit.Word:
    return edit.Word(text, start, end)


def shot(start: float, end: float, focus: float = 0.5) -> edit.Shot:
    return edit.Shot(SRC, start, end, focus)


# --- Taille du texte --------------------------------------------------------

def test_short_word_is_capped_at_base_size():
    assert edit.fit_size("TO") == edit.BASE_SIZE


def test_long_word_shrinks_to_fit_the_frame():
    size = edit.fit_size("DANGEROUS")
    assert size < edit.BASE_SIZE
    # la largeur mesurée du mot doit tenir dans la largeur utile
    assert edit.text_units("DANGEROUS") * size <= edit.FIT_WIDTH + 1


def test_narrow_letters_are_counted_cheaper():
    """Lettres étroites (I, J, L, T) : le mot peut monter plus grand."""
    assert edit.fit_size("ILLINOIS") > edit.fit_size("NONSENSE")


def test_word_width_follows_the_measured_table():
    """« BURN » est large, « IT » est étroit : même nombre de lettres, pas la même taille."""
    assert edit.fit_size("BURN") < edit.fit_size("IT")


# --- Cadence des mots -------------------------------------------------------

def test_word_holds_until_the_next_one_starts():
    planned = edit.plan_words([word("YOU", 0.0), word("TOO", 0.3)], 10.0)
    assert planned[0].start == 0.0
    assert planned[0].end == pytest.approx(0.3)


def test_last_word_holds_until_the_end():
    planned = edit.plan_words([word("YOU", 0.0), word("OUT", 4.0)], 8.0)
    assert planned[-1].end == pytest.approx(8.0)


def test_explicit_end_never_overlaps_the_next_word():
    planned = edit.plan_words([word("YOU", 0.0, 3.0), word("TOO", 1.0)], 10.0)
    assert planned[0].end == pytest.approx(1.0)


def test_minimum_visibility_is_enforced():
    planned = edit.plan_words([word("A", 0.0), word("B", 0.01)], 10.0, minimum=0.2)
    assert planned[0].end - planned[0].start >= 0.2 - 1e-9


def test_words_are_sorted_and_bounded_by_the_duration():
    planned = edit.plan_words([word("LATE", 4.0), word("FIRST", 1.0), word("OUT", 99.0)], 5.0)
    assert [w.label for w in planned] == ["FIRST", "LATE"]
    assert all(0.0 <= w.start < 5.0 for w in planned)


def test_empty_and_blank_words_are_dropped():
    assert edit.plan_words([word("  ", 0.0)], 5.0) == []


# --- Pose des plans ---------------------------------------------------------

def test_shots_are_contiguous_and_cover_the_duration():
    placed = edit.plan_shots([shot(0, 5), shot(20, 25), shot(40, 45)], 10.0)
    assert placed[0].at == 0.0
    for previous, current in zip(placed, placed[1:]):
        assert current.at == pytest.approx(previous.until)
    assert placed[-1].until == pytest.approx(10.0)


def test_short_window_is_extended_in_the_same_source():
    """Plans trop courts : on allonge le dernier dans sa source, pas d'image figée."""
    placed = edit.plan_shots([shot(0, 1), shot(10, 20)], 6.0)
    assert placed[-1].until == pytest.approx(6.0)
    assert placed[-1].length <= 10.0


def test_plan_rejects_missing_shots():
    with pytest.raises(ValueError):
        edit.plan_shots([], 5.0)


def test_plan_rejects_insufficient_coverage():
    with pytest.raises(ValueError):
        edit.plan_shots([shot(0, 2)], 30.0)


def test_focus_is_clamped():
    placed = edit.plan_shots([shot(0, 10, 3.0)], 5.0)
    command = edit.build_command(placed, "l.ass", "a.wav", 0.0, 5.0, "o.mp4")
    graph = " ".join(command)
    assert "*1.0000" in graph


def test_letterbox_is_stripped_before_the_9_16_crop():
    """Une source 2.22:1 dans un cadre 16:9 : les bandes sortent d'abord."""
    placed = edit.plan_shots([edit.Shot(SRC, 0, 4, 0.5, 0.1)], 4.0)
    graph = " ".join(edit.build_command(placed, "l.ass", "a.wav", 0.0, 4.0, "o.mp4"))
    assert "crop=iw:ih*(1-2*0.10000):0:ih*0.10000" in graph
    assert graph.index("ih*0.10000") < graph.index("crop=ih*9/16")


def test_no_band_crop_without_bars():
    placed = edit.plan_shots([shot(0, 4)], 4.0)
    graph = " ".join(edit.build_command(placed, "l.ass", "a.wav", 0.0, 4.0, "o.mp4"))
    assert "ih*(1-2*" not in graph


# --- ASS --------------------------------------------------------------------

def test_ass_emits_one_event_per_word():
    planned = edit.plan_words([word("YOU", 0.0), word("TOO", 0.5)], 2.0)
    ass = edit.build_ass(planned)
    assert ass.count("Dialogue: 1,") == 2
    assert "\\fs" in ass and "YOU" in ass


def test_ass_title_is_hollow_and_optional():
    planned = edit.plan_words([word("YOU", 0.0)], 2.0)
    without = edit.build_ass(planned)
    with_title = edit.build_ass(planned, title="TRAVI$ SCOTT", title_from=0.9, title_to=2.0)
    assert "TRAVI" not in without
    assert "TRAVI$ SCOTT" in with_title
    assert "\\1a&HFF&" in with_title


def test_ass_title_size_can_shrink_for_a_long_title():
    """Un titre long (« BURN THIS SHIT DOWN ») dépasse en 100 : la spec peut le réduire."""
    planned = edit.plan_words([word("YOU", 0.0)], 2.0)
    ass = edit.build_ass(planned, title="BURN THIS SHIT DOWN", title_from=0.0, title_to=1.0, title_size=76)
    assert "\\fs76" in ass
    assert "\\fs100" not in ass


def test_ass_credit_spans_the_whole_clip():
    ass = edit.build_ass([word("YOU", 0.0)], credit="GTA VI", total=18.47)
    assert "GTA VI" in ass
    assert "0:00:00.00,0:00:18.47" in ass


def test_ass_escapes_braces():
    """Une accolade casserait le bloc d'override : elle est remplacée."""
    planned = edit.plan_words([word("A{B}C", 0.0)], 1.0)
    ass = edit.build_ass(planned)
    assert "A(B)C" in ass


# --- Commande ffmpeg --------------------------------------------------------

def test_command_crops_each_shot_to_9_16():
    placed = edit.plan_shots([shot(0, 4), shot(10, 14)], 8.0)
    command = edit.build_command(placed, "l.ass", "a.wav", 0.0, 8.0, "o.mp4")
    graph = command[command.index("-filter_complex") + 1]
    assert graph.count("crop=ih*9/16:ih") == 2
    assert "concat=n=2" in graph
    assert f"scale={edit.W}:{edit.H}" in graph


def test_command_maps_video_and_audio_outputs():
    placed = edit.plan_shots([shot(0, 4)], 4.0)
    command = edit.build_command(placed, "l.ass", "a.wav", 0.0, 4.0, "o.mp4")
    assert "[vo]" in command and "[aout]" in command
    assert command[command.index("-t") + 1] == "4.000"


def test_command_fades_out_before_the_end():
    placed = edit.plan_shots([shot(0, 4)], 4.0)
    graph = " ".join(edit.build_command(placed, "l.ass", "a.wav", 0.0, 4.0, "o.mp4"))
    assert "fade=t=out:st=3.500" in graph


def test_command_can_open_without_a_fade():
    """Une ouverture noire donnerait une vignette noire sur TikTok."""
    placed = edit.plan_shots([shot(0, 4)], 4.0)
    graph = " ".join(edit.build_command(placed, "l.ass", "a.wav", 0.0, 4.0, "o.mp4", fade_in=0.0))
    assert "fade=t=in" not in graph
    assert "fade=t=out:st=3.500" in graph

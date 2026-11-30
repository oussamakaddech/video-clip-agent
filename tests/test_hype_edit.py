"""Tests du short « hype » (`scripts/hype_edit.py`).

Logique pure uniquement : grille de beats, pose des coupes, textes, ASS,
commande ffmpeg. Aucun binaire, aucun audio.
"""

from __future__ import annotations

import re

import pytest

from scripts import hype_edit as hype

SRC = "source.mp4"


def shot(start: float, focus: float = 0.5, bars: float = 0.0) -> hype.Shot:
    return hype.Shot(SRC, start, focus, bars)


# --- Grille de beats --------------------------------------------------------

def test_grid_starts_at_zero_and_follows_the_tempo():
    cuts = hype.beat_grid(120, 4.0)  # 0,5 s par temps
    assert cuts[0] == 0.0
    assert cuts == pytest.approx([0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5])


def test_grid_can_cut_every_two_beats():
    cuts = hype.beat_grid(120, 3.0, every=2)  # une coupe par seconde
    assert cuts == pytest.approx([0.0, 1.0, 2.0])


def test_grid_uses_the_offset_as_phase():
    cuts = hype.beat_grid(120, 3.0, offset=0.3)
    # 0,3 puis 0,8, 1,3… : la première coupe reste à 0, le temps fort à 0,3.
    assert cuts[0] == 0.0
    assert cuts[1] == pytest.approx(0.3)
    assert cuts[2] == pytest.approx(0.8)


def test_grid_ignores_a_beat_too_close_to_the_start():
    cuts = hype.beat_grid(120, 3.0, offset=0.1)
    assert cuts[1] == pytest.approx(0.6)


def test_grid_rejects_a_zero_tempo():
    with pytest.raises(ValueError):
        hype.beat_grid(0, 5.0)


# --- Pose des coupes --------------------------------------------------------

def test_each_cut_lasts_until_the_next_and_covers_the_duration():
    placed = hype.plan_cuts([shot(0), shot(10)], [0.0, 0.5, 1.0], 1.4)
    assert [p.length for p in placed] == pytest.approx([0.5, 0.5, 0.4])
    assert placed[-1].until == pytest.approx(1.4)
    for previous, current in zip(placed, placed[1:]):
        assert current.at == pytest.approx(previous.until)


def test_shots_cycle_when_there_are_more_cuts_than_shots():
    placed = hype.plan_cuts([shot(1.0), shot(2.0)], [0.0, 0.5, 1.0, 1.5], 2.0)
    assert [p.shot.start for p in placed] == [1.0, 2.0, 1.0, 2.0]


def test_no_cut_means_one_plan_over_the_whole_clip():
    placed = hype.plan_cuts([shot(3.0)], [], 6.0)
    assert len(placed) == 1
    assert placed[0].at == 0.0 and placed[0].until == pytest.approx(6.0)


def test_plan_rejects_an_empty_shot_list():
    with pytest.raises(ValueError):
        hype.plan_cuts([], [0.0, 1.0], 2.0)


# --- Textes -----------------------------------------------------------------

def test_caption_holds_until_the_next_one():
    planned = hype.plan_captions(
        [hype.Caption("GTA 6", 0.0), hype.Caption("IS INSANE", 1.5)], 4.0
    )
    assert planned[0].end == pytest.approx(1.5)
    assert planned[-1].end == pytest.approx(4.0)


def test_captions_are_sorted_and_bounded_by_the_duration():
    planned = hype.plan_captions(
        [hype.Caption("LATE", 3.0), hype.Caption("FIRST", 0.5), hype.Caption("OUT", 99.0)], 4.0
    )
    assert [c.label for c in planned] == ["FIRST", "LATE"]
    assert all(0.0 <= c.start < 4.0 for c in planned)


def test_blank_captions_are_dropped():
    assert hype.plan_captions([hype.Caption("   ", 0.0)], 3.0) == []


# --- ASS --------------------------------------------------------------------

def test_ass_emits_one_event_per_caption():
    captions = hype.plan_captions([hype.Caption("GTA 6", 0.0), hype.Caption("WOW", 1.0)], 2.0)
    ass = hype.build_ass(captions, total=2.0)
    assert ass.count("Dialogue: 1,") == 2
    assert "\\fscx112" in ass and "GTA 6" in ass


def test_ass_hook_is_yellow_and_animated():
    ass = hype.build_ass([], hook="GTA 6 IS INSANE", hook_to=1.5, total=4.0)
    assert "Dialogue: 2," in ass
    assert "GTA 6 IS INSANE" in ass
    assert hype.YELLOW in ass
    assert "\\t(0,130" in ass


def test_ass_credit_spans_the_clip():
    ass = hype.build_ass([], credit="Rockstar", total=12.0)
    assert "Rockstar" in ass
    assert "0:00:00.00,0:00:12.00" in ass


def test_ass_wraps_long_captions():
    ass = hype.build_ass([hype.Caption("BURN THIS SHIT DOWN", 0.0)], total=2.0)
    assert "\\N" in ass


def test_ass_escapes_braces():
    ass = hype.build_ass([hype.Caption("A{B}C", 0.0)], total=1.0)
    assert "A(B)C" in ass


# --- Commande ffmpeg --------------------------------------------------------

def test_command_crops_each_cut_to_9_16():
    placed = hype.plan_cuts([shot(0), shot(10)], [0.0, 0.5, 1.0], 1.5)
    command = hype.build_command(placed, "h.ass", "a.wav", 0.0, 1.5, "o.mp4")
    graph = command[command.index("-filter_complex") + 1]
    assert graph.count("crop=ih*9/16:ih") == 3
    assert "concat=n=3" in graph


def test_command_punches_in_with_zoompan():
    placed = hype.plan_cuts([shot(0)], [0.0, 0.5], 0.5)
    graph = " ".join(hype.build_command(placed, "h.ass", "a.wav", 0.0, 0.5, "o.mp4"))
    assert "zoompan=" in graph
    assert "min(1+" in graph and "1.100" in graph


def test_command_flashes_after_the_first_cut_only():
    placed = hype.plan_cuts([shot(0), shot(9)], [0.0, 0.5, 1.0], 1.0)
    graph = " ".join(hype.build_command(placed, "h.ass", "a.wav", 0.0, 1.0, "o.mp4"))
    # Un seul flash (la 2e coupe) : la première image doit rester l'image.
    assert graph.count("fade=t=in") == 1
    assert "color=white" in graph


def test_command_flash_can_be_disabled():
    placed = hype.plan_cuts([shot(0), shot(9)], [0.0, 0.5, 1.0], 1.0)
    graph = " ".join(hype.build_command(placed, "h.ass", "a.wav", 0.0, 1.0, "o.mp4", flash=0))
    assert "fade=t=in" not in graph


def test_letterbox_is_stripped_before_the_9_16_crop():
    placed = hype.plan_cuts([hype.Shot(SRC, 0, 0.5, 0.1)], [0.0], 0.5)
    graph = " ".join(hype.build_command(placed, "h.ass", "a.wav", 0.0, 0.5, "o.mp4"))
    assert "crop=iw:ih*(1-2*0.10000):0:ih*0.10000" in graph
    assert graph.index("ih*0.10000") < graph.index("crop=ih*9/16")


def test_command_maps_video_audio_and_fades_out():
    placed = hype.plan_cuts([shot(0)], [0.0], 4.0)
    command = hype.build_command(placed, "h.ass", "a.wav", 0.0, 4.0, "o.mp4")
    graph = " ".join(command)
    assert "[vo]" in command and "[aout]" in command
    assert "fade=t=out:st=3.650" in graph
    assert command[command.index("-t", command.index("-map")) + 1] == "4.000"


def test_command_trims_each_segment_to_whole_frames():
    placed = hype.plan_cuts([shot(0), shot(10)], [0.0, 0.5, 1.0], 1.4)
    graph = " ".join(hype.build_command(placed, "h.ass", "a.wav", 0.0, 1.4, "o.mp4"))
    trims = [int(value) for value in re.findall(r"trim=end_frame=(\d+)", graph)]
    assert len(trims) == 3
    # 1,4 s à 30 fps : 42 images au total, sans dérive cumulative.
    assert sum(trims) == 42
    assert "setpts=PTS-STARTPTS" in graph

from __future__ import annotations

from pathlib import Path

import pytest

from clipagent.config import Settings
from clipagent.editing import (
    EditPlan,
    Shot,
    Timeline,
    build_edit_plan,
    build_render_pieces,
    edit_summary,
    normalize_camera_mode,
    plan_camera_shots,
    plan_silence_cuts,
    quantize_shots,
    quantize_timeline,
)
from clipagent.facecam import FaceBox
from clipagent.ffmpeg import build_edit_command, build_punch_filter
from clipagent.models import Clip, Segment
from clipagent.pipeline import build_clip_edit_plan, write_clip_ass
from clipagent.styles import STYLES
from clipagent.transcript import Transcript, parse_srt


def _seg(index: int, start: float, end: float, text: str = "phrase") -> Segment:
    return Segment(index=index, start=start, end=end, text=text)


# --- Silences -------------------------------------------------------------
def test_plan_silence_cuts_removes_long_gaps_but_keeps_speech():
    segments = [_seg(1, 0.0, 3.0), _seg(2, 5.0, 8.0)]
    timeline = plan_silence_cuts(0.0, 10.0, segments, min_silence=0.85, keep_silence=0.30)
    assert timeline.cuts >= 1
    assert timeline.removed > 0
    assert timeline.duration < 10.0
    # la parole reste intégralement dans les plages conservées
    for start, end in ((0.0, 3.0), (5.0, 8.0)):
        covered = [
            (max(start, a), min(end, b))
            for a, b in timeline.ranges
            if min(end, b) > max(start, a)
        ]
        assert sum(b - a for a, b in covered) == end - start
    # le gap de 2 s est réduit à ~keep_silence
    gap_kept = timeline.duration - 3.0 - 3.0
    assert 0.15 <= gap_kept <= 0.46


def test_plan_silence_cuts_trims_head_and_tail():
    segments = [_seg(1, 2.0, 6.0)]
    timeline = plan_silence_cuts(0.0, 9.0, segments, min_silence=0.5, keep_silence=0.2)
    assert timeline.ranges[0][0] <= 0.11
    assert 6.0 <= timeline.ranges[-1][1] <= 9.0
    assert timeline.removed > 3.0


def test_plan_silence_cuts_keeps_short_gaps_untouched():
    segments = [_seg(1, 0.0, 4.0), _seg(2, 4.4, 9.0)]
    timeline = plan_silence_cuts(0.0, 9.0, segments)
    assert timeline.is_continuous
    assert timeline.ranges == ((0.0, 9.0),)
    assert timeline.removed == 0.0


def test_plan_silence_cuts_without_speech_is_continuous():
    timeline = plan_silence_cuts(0.0, 12.0, [])
    assert timeline.is_continuous
    assert timeline.duration == 12.0
    assert timeline.map_time(6.0) == 6.0


def test_plan_silence_cuts_uses_origin_for_absolute_transcript():
    # Transcription absolue : le clip démarre à 100 s.
    segments = [_seg(1, 100.0, 103.0), _seg(2, 106.0, 110.0)]
    timeline = plan_silence_cuts(100.0, 12.0, segments)
    assert timeline.removed > 1.0
    assert timeline.duration < 12.0


# --- Timeline -------------------------------------------------------------
def test_timeline_map_and_unmap_roundtrip():
    timeline = Timeline(ranges=((0.0, 2.0), (4.0, 9.0)), duration=7.0, source_duration=10.0, removed=3.0)
    assert timeline.map_time(0.0) == 0.0
    assert timeline.map_time(1.0) == 1.0
    assert timeline.map_time(2.0) == 2.0
    # le trou [2, 4] est écrasé au point de sortie 2.0
    assert timeline.map_time(3.0) == 2.0
    assert timeline.map_time(4.0) == 2.0
    assert timeline.map_time(6.0) == 4.0
    assert timeline.map_time(9.0) == 7.0
    assert timeline.map_time(50.0) == 7.0
    for source in (0.0, 1.5, 2.0, 4.5, 7.0, 9.0):
        assert abs(timeline.unmap_time(timeline.map_time(source)) - source) < 1e-6
    assert timeline.unmap_time(99.0) == 9.0


def test_timeline_cuts_counts_head_tail_and_inner_gaps():
    inner = Timeline(ranges=((1.0, 3.0), (5.0, 9.0)), duration=6.0, source_duration=10.0, removed=4.0)
    assert inner.cuts == 3  # tête + 1 trou + queue
    assert not inner.is_continuous
    assert Timeline.continuous(5.0).is_continuous
    assert Timeline(ranges=(), duration=0.0).map_time(2.0) == 0.0


# --- Caméra ---------------------------------------------------------------
def test_normalize_camera_mode_falls_back_on_style_then_static():
    assert normalize_camera_mode("AUTO") == "auto"
    assert normalize_camera_mode("dynamic") == "dynamic"
    assert normalize_camera_mode("inconnu") == "static"
    assert normalize_camera_mode(None, STYLES["gaming"]) == "auto"
    assert normalize_camera_mode(None, STYLES["default"]) == "static"
    assert normalize_camera_mode("off", STYLES["gaming"]) == "off"


def test_camera_static_keeps_single_style_layout():
    face_style = STYLES["gaming"]
    shots = plan_camera_shots(duration=20.0, style=face_style, camera_mode="static", has_facecam=True)
    assert len(shots) == 1
    assert shots[0].layout == "cam-bottom"
    assert shots[0].start == 0.0 and shots[0].end == 20.0

    full_style = STYLES["punch"]
    shots = plan_camera_shots(duration=20.0, style=full_style, camera_mode="static", has_facecam=False)
    assert len(shots) == 1
    assert shots[0].layout == "full"


def test_camera_off_forces_full_frame_without_camera():
    shots = plan_camera_shots(
        duration=25.0, style=STYLES["gaming"], camera_mode="off", has_facecam=True
    )
    assert len(shots) == 1
    assert shots[0].layout == "full"


def test_camera_facecam_holds_camera_layout():
    shots = plan_camera_shots(
        duration=25.0, style=STYLES["gaming"], camera_mode="facecam", has_facecam=True
    )
    assert len(shots) == 1
    assert shots[0].layout == "cam-bottom"


def test_camera_auto_with_facecam_opens_on_camera_then_alternates():
    segments = [_seg(i, 4.0 * i, 4.0 * i + 3.5) for i in range(1, 12)]
    shots = plan_camera_shots(
        duration=40.0,
        segments=segments,
        origin=0.0,
        style=STYLES["gaming"],
        camera_mode="auto",
        has_facecam=True,
        hook_duration=3.0,
    )
    assert len(shots) >= 4
    # ouverture sur la caméra du streamer (accroche)
    assert shots[0].layout == "cam-bottom"
    assert 3.5 <= shots[0].end <= 6.0
    layouts = [shot.layout for shot in shots]
    assert "full" in layouts
    assert any(layout in {"pip", "cam-bottom"} for layout in layouts[1:])
    # plans contigus, couvrant tout l'extrait
    assert shots[0].start == 0.0
    assert abs(shots[-1].end - 40.0) < 1e-6
    for previous, current in zip(shots, shots[1:]):
        assert abs(previous.end - current.start) < 1e-6
    # les punch-ins sur le contenu sont des gros plans
    assert any(shot.layout == "full" and shot.zoom > 1.0 for shot in shots)


def test_camera_auto_snaps_cuts_on_sentence_starts():
    # Une phrase commence à 4,6 s, juste après la cible d'ouverture (4,0 s).
    segments = [
        _seg(1, 0.0, 3.0),
        _seg(2, 4.6, 10.0),
        _seg(3, 14.5, 20.0),
    ]
    shots = plan_camera_shots(
        duration=30.0,
        segments=segments,
        origin=0.0,
        style=STYLES["gaming"],
        camera_mode="auto",
        has_facecam=True,
        hook_duration=3.0,
    )
    ends = [round(shot.end, 2) for shot in shots[:-1]]
    assert any(abs(end - 4.6) < 0.01 for end in ends)


def test_camera_auto_without_facecam_rhythms_with_punch_ins():
    shots = plan_camera_shots(
        duration=25.0, style=STYLES["punch"], camera_mode="auto", has_facecam=False
    )
    assert len(shots) >= 3
    assert all(shot.layout == "full" for shot in shots)
    zooms = [shot.zoom for shot in shots]
    assert max(zooms) > STYLES["punch"].zoom
    # alternance gros plan / retour au cadrage de base
    assert any(abs(zoom - STYLES["punch"].zoom) < 1e-6 for zoom in zooms)


def test_camera_auto_short_clip_stays_single_shot():
    shots = plan_camera_shots(
        duration=3.0, style=STYLES["gaming"], camera_mode="auto", has_facecam=True
    )
    assert len(shots) == 1
    assert shots[0].layout == "cam-bottom"


def test_dynamic_mode_cuts_faster_than_auto():
    segments = [_seg(i, 3.0 * i, 3.0 * i + 2.5) for i in range(1, 20)]
    auto = plan_camera_shots(
        duration=50.0, segments=segments, style=STYLES["gaming"], camera_mode="auto", has_facecam=True
    )
    dynamic = plan_camera_shots(
        duration=50.0, segments=segments, style=STYLES["gaming"], camera_mode="dynamic", has_facecam=True
    )
    assert len(auto) >= 3 and len(dynamic) >= 3
    assert len(dynamic) > len(auto)


# --- Croisement plans / silences ------------------------------------------
def test_build_render_pieces_crops_shots_on_kept_ranges():
    shots = [Shot(0.0, 10.0, layout="full"), Shot(10.0, 20.0, layout="cam-bottom")]
    timeline = Timeline(ranges=((0.0, 4.0), (8.0, 20.0)), duration=16.0, source_duration=20.0, removed=4.0)
    pieces = build_render_pieces(shots, timeline)
    assert [(round(p.start, 2), round(p.end, 2), p.layout) for p in pieces] == [
        (0.0, 4.0, "full"),
        (8.0, 10.0, "full"),
        (10.0, 20.0, "cam-bottom"),
    ]
    assert all(piece.duration > 0 for piece in pieces)


def test_quantize_timeline_aligns_ranges_on_frames_without_cutting_speech():
    raw = Timeline(
        ranges=((0.0, 3.11), (5.47, 10.0)),
        duration=7.64,
        source_duration=10.0,
        removed=2.36,
    )
    quantized = quantize_timeline(raw, fps=30, source_duration=10.0)
    for start, end in quantized.ranges:
        assert abs(start * 30 - round(start * 30)) < 1e-6
        assert abs(end * 30 - round(end * 30)) < 1e-6
    # arrondi vers l'extérieur : la parole [0, 3.11] et [5.47, 10] reste couverte
    assert quantized.ranges[0][1] >= 3.11
    assert quantized.ranges[1][0] <= 5.47
    assert abs(quantized.duration * 30 - round(quantized.duration * 30)) < 1e-3
    # une timeline continue reste continue et alignée
    continuous = quantize_timeline(Timeline.continuous(10.0), fps=25, source_duration=10.0)
    assert continuous.is_continuous
    assert abs(continuous.duration * 25 - round(continuous.duration * 25)) < 1e-6


def test_quantize_shots_aligns_boundaries_and_keeps_last_frame():
    shots = [Shot(0.0, 2.01, layout="full"), Shot(2.01, 5.99, layout="cam-bottom")]
    quantized = quantize_shots(shots, duration=6.0, fps=30)
    assert quantized[0].start == 0.0
    assert quantized[-1].end == 6.0
    for shot in quantized:
        assert abs(shot.start * 30 - round(shot.start * 30)) < 1e-6
        assert abs(shot.end * 30 - round(shot.end * 30)) < 1e-6
    for previous, current in zip(quantized, quantized[1:]):
        assert previous.end == current.start
    assert quantize_shots([], 2.0, fps=30)[0].end == 2.0


def test_build_edit_plan_quantizes_every_piece_to_the_frame_grid():
    segments = [_seg(1, 0.0, 3.0), _seg(2, 6.0, 10.0), _seg(3, 14.0, 18.0)]
    plan = build_edit_plan(
        duration=18.0,
        segments=segments,
        origin=0.0,
        style=STYLES["gaming"],
        has_facecam=True,
        fps=25,
    )
    for piece in plan.pieces:
        assert abs(piece.start * 25 - round(piece.start * 25)) < 1e-4
        assert abs(piece.end * 25 - round(piece.end * 25)) < 1e-4
        assert piece.end > piece.start
    for range_start, range_end in plan.timeline.ranges:
        assert abs(range_start * 25 - round(range_start * 25)) < 1e-6
        assert abs(range_end * 25 - round(range_end * 25)) < 1e-6
    assert abs(plan.source_duration * 25 - round(plan.source_duration * 25)) < 1e-6
    # la somme des morceaux rendus correspond à la durée de sortie
    assert abs(sum(piece.duration for piece in plan.pieces) - plan.timeline.duration) < 1e-4


def test_camera_cut_falls_back_to_nearest_sentence_start():
    # Phrases longues : aucun début de phrase dans la fenêtre idéale, mais un
    # début juste à côté. La coupe doit s'y caler plutôt que tomber au milieu.
    segments = [_seg(1, 0.0, 3.0), _seg(2, 9.5, 12.0), _seg(3, 18.0, 22.0)]
    shots = plan_camera_shots(
        duration=30.0,
        segments=segments,
        origin=0.0,
        style=STYLES["gaming"],
        camera_mode="auto",
        has_facecam=True,
        hook_duration=3.0,
    )
    ends = [round(shot.end, 2) for shot in shots[:-1]]
    assert any(abs(end - 9.5) < 0.01 for end in ends)


def test_build_edit_plan_keeps_legacy_when_static_without_cuts():
    plan = build_edit_plan(
        duration=15.0,
        segments=[_seg(1, 0.0, 15.0)],
        origin=0.0,
        style=STYLES["default"],
        has_facecam=False,
    )
    assert plan.camera_mode == "static"
    assert not plan.needs_edit
    assert plan.output_duration == 15.0
    assert len(plan.pieces) == 1
    assert not plan.tightened


def test_build_edit_plan_tightens_silences_from_style_and_override():
    segments = [_seg(1, 0.0, 3.0), _seg(2, 6.0, 10.0), _seg(3, 14.0, 18.0)]
    style_plan = build_edit_plan(
        duration=18.0, segments=segments, origin=0.0, style=STYLES["gaming"], has_facecam=True
    )
    assert style_plan.tightened is True
    assert style_plan.timeline.removed > 3.0
    assert style_plan.needs_edit is True
    assert len(style_plan.pieces) > 0
    assert abs(style_plan.output_duration - style_plan.timeline.duration) < 1e-3

    # override explicite : désactive même si le style resserre
    forced_off = build_edit_plan(
        duration=18.0,
        segments=segments,
        origin=0.0,
        style=STYLES["gaming"],
        tighten=False,
        camera_mode="static",
        has_facecam=False,
    )
    assert forced_off.tightened is False
    assert not forced_off.needs_edit
    assert forced_off.output_duration == 18.0

    # override explicite : active sur un style statique
    forced_on = build_edit_plan(
        duration=18.0,
        segments=segments,
        origin=0.0,
        style=STYLES["clean"],
        tighten=True,
        camera_mode="static",
        has_facecam=False,
    )
    assert forced_on.tightened is True
    assert forced_on.timeline.removed > 0


def test_edit_plan_queries_and_serialization():
    shots = (Shot(0.0, 5.0, layout="cam-bottom"), Shot(5.0, 12.0, layout="full", zoom=1.1))
    timeline = Timeline(ranges=((0.0, 4.0), (6.0, 12.0)), duration=10.0, source_duration=12.0, removed=2.0)
    plan = build_edit_plan(
        duration=12.0,
        segments=[],
        style=STYLES["punch"],
        camera_mode="static",
        tighten=False,
        has_facecam=False,
    )
    plan = EditPlan(
        shots=shots,
        timeline=timeline,
        pieces=build_render_pieces(shots, timeline),
        source_duration=12.0,
        output_duration=timeline.duration,
        camera_mode="dynamic",
        tightened=True,
    )
    assert plan.layout_at(1.0) == "cam-bottom"
    assert plan.layout_at(6.0) == "full"
    # temps de sortie : le trou [4, 6] est écrasé au temps 4
    assert plan.layout_at(3.9, output=True) == "cam-bottom"
    assert plan.layout_at(4.0, output=True) == "cam-bottom"
    assert plan.layout_at(5.0, output=True) == "full"
    assert plan.layout_changes() == 1
    assert plan.layouts == ["cam-bottom", "full"]
    data = plan.to_dict()
    assert data["output_duration"] == 10.0
    assert data["layout_changes"] == 1
    assert len(data["shots"]) == 2 and len(data["pieces"]) == 2
    assert "2 plan(s)" in edit_summary(plan)
    assert "silences resserrés" in edit_summary(plan)
    assert plan.shot_at(6.0).layout == "full"


def test_build_clip_edit_plan_uses_settings_overrides():
    clip = Clip(index=1, start=10.0, end=30.0, title="T")
    transcript = Transcript(
        segments=[_seg(1, 10.0, 14.0), _seg(2, 18.0, 24.0), _seg(3, 26.0, 30.0)]
    )
    settings = Settings(style="default", camera_mode="auto", tighten_silences=True)
    plan = build_clip_edit_plan(
        clip, transcript, STYLES["default"], settings, origin=clip.start, has_facecam=False
    )
    assert plan.camera_mode == "auto"
    assert plan.tightened is True
    assert plan.needs_edit is True
    # sans la transcription, aucun resserrement ni coupe calée : reste valide
    without = build_clip_edit_plan(
        clip, None, STYLES["default"], settings, origin=clip.start, has_facecam=False
    )
    assert without.needs_edit is True
    assert without.source_duration == 20.0


# --- Commande ffmpeg multi-plans ------------------------------------------
def test_punch_filter_crops_and_scales_around_focus():
    assert build_punch_filter(1080, 1920, 1.0) == ""
    punch = build_punch_filter(1080, 1920, 2.0, focus_x=0.0, focus_y=1.0)
    assert "crop=540:960:0:960" in punch
    assert "scale=1080:1920:flags=lanczos" in punch


def test_build_edit_command_concatenates_pieces_and_applies_global_filters(tmp_path):
    sub = tmp_path / "clip.ass"
    sub.write_text("[Script Info]\n", encoding="utf-8")
    plan = EditPlan(
        shots=(Shot(0.0, 12.0, layout="full", zoom=1.1),),
        timeline=Timeline(ranges=((0.0, 4.0), (8.0, 12.0)), duration=8.0, source_duration=12.0, removed=4.0),
        pieces=(
            Shot(0.0, 4.0, layout="full", zoom=1.1),
            Shot(8.0, 12.0, layout="cam-bottom", zoom=1.0),
        ),
        source_duration=12.0,
        output_duration=8.0,
        camera_mode="dynamic",
        tightened=True,
    )
    face = FaceBox(x=100, y=80, width=60, height=60, frame_width=1280, frame_height=720)
    command = build_edit_command(
        "ffmpeg",
        "video.mp4",
        "out.mp4",
        plan=plan,
        clip_start=10.0,
        subtitles=sub,
        face_box=face,
        face_layout="cam-bottom",
        with_audio=True,
        vignette=True,
    )
    assert command[0] == "ffmpeg"
    assert command[-1] == "out.mp4"
    # un input par morceau, avec seek d'entrée au bon endroit
    assert command.count("-i") == 2
    assert "10.000" in command and "18.000" in command
    fc = command[command.index("-filter_complex") + 1]
    assert "concat=n=2:v=1:a=0[vcat]" in fc
    assert "concat=n=2:v=0:a=1[acat]" in fc
    assert "vignette=PI/6" in fc
    assert "subtitles=" in fc
    assert "crop=982:1746" in fc  # punch-in zoom 1.1 sur le morceau plein cadre
    assert "loudnorm=" in fc
    assert "-map" in command and "[v]" in command and "[a]" in command


def test_build_edit_command_quantizes_pieces_to_whole_frames():
    plan = build_edit_plan(
        duration=10.0,
        segments=[],
        style=STYLES["default"],
        camera_mode="off",
        tighten=False,
        has_facecam=False,
        fps=30,
    )
    command = build_edit_command(
        "ffmpeg", "video.mp4", "out.mp4", plan=plan, clip_start=2.0, with_audio=True, fps=30
    )
    fc = command[command.index("-filter_complex") + 1]
    # 10 s à 30 im/s = 300 images ; le son est borné à la même durée exacte
    assert "trim=end_frame=300" in fc
    assert "atrim=end=10.000" in fc
    # la marge d'une image dans -t évite les arrondis de timestamp ffmpeg
    assert "10.033" in command


def test_build_edit_command_filter_seek_trims_instead_of_input_seek():
    plan = EditPlan(
        shots=(Shot(0.0, 10.0),),
        timeline=Timeline.continuous(10.0),
        pieces=(Shot(2.0, 5.0), Shot(6.0, 10.0)),
        source_duration=10.0,
        output_duration=10.0,
    )
    command = build_edit_command(
        "ffmpeg", "fragment.webm", "out.mp4", plan=plan, clip_start=1.5, with_audio=True, seek="filter"
    )
    assert "-ss" not in command
    fc = command[command.index("-filter_complex") + 1]
    assert "trim=start=3.500:end=6.500" in fc
    assert "atrim=start=3.500:end=6.500" in fc
    assert "atrim=start=7.500:end=11.500" in fc
    # chaque morceau vidéo est borné à un nombre entier d'images (90 = 3 s à 30 im/s)
    assert "trim=end_frame=90" in fc
    assert "atrim=start=7.500:end=11.500" in fc
    # une seule piste sans audio : pas de map audio
    silent = build_edit_command(
        "ffmpeg", "fragment.webm", "out.mp4", plan=plan, clip_start=1.5, with_audio=False, seek="filter"
    )
    assert "-c:a" not in silent


def test_build_edit_command_with_single_piece_and_logo(tmp_path):
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"fake")
    plan = EditPlan(
        shots=(Shot(0.0, 5.0),),
        timeline=Timeline.continuous(5.0),
        pieces=(Shot(0.0, 5.0),),
        source_duration=5.0,
        output_duration=5.0,
    )
    command = build_edit_command(
        "ffmpeg", "v.mp4", "o.mp4", plan=plan, logo=logo, with_audio=False, encoder="libx265"
    )
    fc = command[command.index("-filter_complex") + 1]
    assert "[v0]null[vcat]" in fc
    assert "concat=" not in fc
    assert "[1:v]scale=120:-1:flags=lanczos[logo_s]" in fc
    assert "overlay=40:40[v]" in fc
    assert "libx265" in command


def test_build_edit_command_rejects_empty_plan():
    import pytest

    from clipagent.ffmpeg import FFmpegError

    plan = EditPlan(
        shots=(),
        timeline=Timeline.continuous(0.0),
        pieces=(),
        source_duration=0.0,
        output_duration=0.0,
    )
    with pytest.raises(FFmpegError):
        build_edit_command("ffmpeg", "v.mp4", "o.mp4", plan=plan)


# --- Sous-titres recalés et emphases d'accroche ---------------------------
SRT = """1
00:00:10,000 --> 00:00:15,000
Première phrase de l'extrait.

2
00:00:20,000 --> 00:00:30,000
Deuxième phrase très importante.

3
00:00:35,000 --> 00:00:40,000
Troisième phrase finale.
"""


def test_write_clip_ass_remaps_subtitles_to_output_time(tmp_path):
    transcript = Transcript(segments=parse_srt(SRT))
    clip = Clip(index=1, start=10.0, end=40.0, title="T")
    # coupé : [0,12] et [22,30] conservés sur 30 s source (on retire [12,22])
    timeline = Timeline(ranges=((0.0, 12.0), (22.0, 30.0)), duration=20.0, source_duration=30.0, removed=10.0)
    path = write_clip_ass(
        transcript,
        clip,
        tmp_path / "clip.ass",
        STYLES["default"],
        hook_text="ET SI L'IA FAISAIT TOUT ?",
        timeline=timeline,
    )
    content = path.read_text(encoding="utf-8")
    # segment 1 (10→15 abs = 0→5 local) inchangé
    assert "0:00:00.00,0:00:05.00" in content
    # segment 2 (20→30 abs = 10→20 local) : la fin tombe dans le trou → coupée à 12
    assert "0:00:10.00,0:00:12.00" in content
    # segment 3 (35→40 abs = 25→30 local) : recalé sur 15→20 (trou écrasé)
    assert "Troisième" in content
    assert "0:00:15.00,0:00:20.00" in content
    # l'accroche démarre toujours à 0 sur la sortie
    assert "Dialogue: 1,0:00:00.00,0:00:03.00,Hook" in content


def test_write_clip_ass_remaps_relative_fragment_reference(tmp_path):
    # transcript relatif au fragment : clip à [offset=2, offset+10]
    srt = """1
00:00:02,000 --> 00:00:06,000
Début.

2
00:00:08,000 --> 00:00:12,000
Suite.
"""
    transcript = Transcript(segments=parse_srt(srt))
    clip = Clip(index=1, start=100.0, end=110.0, title="T")
    timeline = Timeline(ranges=((0.0, 4.0), (6.0, 10.0)), duration=8.0, source_duration=10.0, removed=2.0)
    path = write_clip_ass(
        transcript,
        clip,
        tmp_path / "frag.ass",
        STYLES["default"],
        absolute=False,
        offset=2.0,
        hook_text="HOOK COURT",
        timeline=timeline,
    )
    content = path.read_text(encoding="utf-8")
    assert "0:00:00.00,0:00:04.00" in content
    # 8→12 relatif = 6→10 local → 4→8 en sortie
    assert "0:00:04.00,0:00:08.00" in content
    assert "Dialogue: 1,0:00:00.00,0:00:03.00,Hook" in content
    assert "1.500" not in content


def test_write_clip_ass_emphasis_colorizes_strongest_word(tmp_path):
    transcript = Transcript(segments=parse_srt(SRT))
    clip = Clip(index=1, start=10.0, end=40.0, title="T")
    path = write_clip_ass(
        transcript,
        clip,
        tmp_path / "hook.ass",
        STYLES["gaming"],
        hook_text="POURQUOI PERSONNE N'EN PARLE",
    )
    hook_lines = [
        line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue: 1,")
    ]
    assert len(hook_lines) == 1
    hook = hook_lines[0]
    # couleur d'accent du style gaming (#7CFF00 → &H0000FF7C)
    assert r"\c&H0000FF7C&" in hook
    assert "POURQUOI" in hook and "PARLE" in hook
    # l'animation d'entrée du hook est conservée
    assert r"\fad(80,140)" in hook
    # le mot accentué est encadré par des balises, la couleur de base est restaurée
    accent_pos = hook.index(r"\c&H0000FF7C&")
    assert r"\c&H00FFFFFF&" in hook[accent_pos:]


def test_write_clip_ass_short_hook_has_no_emphasis(tmp_path):
    transcript = Transcript(segments=parse_srt(SRT))
    clip = Clip(index=1, start=10.0, end=40.0, title="T")
    path = write_clip_ass(
        transcript,
        clip,
        tmp_path / "short.ass",
        STYLES["tiktok"],
        hook_text="LE HOOK",
    )
    hook_lines = [
        line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue: 1,")
    ]
    assert hook_lines and r"\c&H" not in hook_lines[0]
    assert "LE HOOK" in hook_lines[0]


def test_write_clip_ass_with_edit_plan_positions_subtitles_per_layout(tmp_path):
    transcript = Transcript(segments=parse_srt(SRT))
    clip = Clip(index=1, start=10.0, end=40.0, title="T")
    timeline = Timeline.continuous(30.0)
    shots = (
        Shot(0.0, 10.0, layout="cam-bottom"),
        Shot(10.0, 30.0, layout="full"),
    )
    plan = EditPlan(
        shots=shots,
        timeline=timeline,
        pieces=shots,
        source_duration=30.0,
        output_duration=30.0,
        camera_mode="auto",
    )
    path = write_clip_ass(
        transcript,
        clip,
        tmp_path / "edit.ass",
        STYLES["gaming"],
        edit_plan=plan,
    )
    dialogues = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue: 0,")]
    assert dialogues
    # gaming : bande caméra 42 % → marge 836 → y=1084 ; plein cadre marge 320 → y=1600
    cam_lines = [line for line in dialogues if r"\pos(540,1084)" in line]
    full_lines = [line for line in dialogues if r"\pos(540,1600)" in line]
    assert cam_lines and full_lines
    assert all(r"\an2\pos(540," in line for line in dialogues)


def test_write_clip_ass_karaoke_restores_base_color_without_style_reset(tmp_path):
    srt = """1
00:00:10,000 --> 00:00:14,000
Première phrase karaoké ici.

2
00:00:20,000 --> 00:00:24,000
Deuxième phrase karaoké là.
"""
    transcript = Transcript(segments=parse_srt(srt))
    clip = Clip(index=1, start=10.0, end=24.0, title="T")
    shots = (Shot(0.0, 4.0, layout="cam-bottom"), Shot(4.0, 14.0, layout="full"))
    plan = EditPlan(
        shots=shots,
        timeline=Timeline.continuous(14.0),
        pieces=shots,
        source_duration=14.0,
        output_duration=14.0,
        camera_mode="auto",
    )
    path = write_clip_ass(
        transcript,
        clip,
        tmp_path / "karaoke.ass",
        STYLES["gaming"],
        hook_text="POURQUOI PERSONNE N'EN PARLE",
        edit_plan=plan,
    )
    lines = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("Dialogue: 0,")
    ]
    sub_lines = [line for line in lines if r"\fscx108" in line]
    assert sub_lines
    # le mot surligné restaure la couleur de base, sans \r qui effacerait le \pos
    assert all(r"\r" not in line for line in lines)
    assert all(r"\c&H00FFFFFF&" in line for line in sub_lines)
    # le repositionnement par plan est conservé sur chaque événement karaoké
    assert all(r"\an2\pos(540," in line for line in lines)


def test_write_clip_ass_without_edit_plan_keeps_legacy_positions(tmp_path):
    transcript = Transcript(segments=parse_srt(SRT))
    clip = Clip(index=1, start=10.0, end=40.0, title="T")
    path = write_clip_ass(transcript, clip, tmp_path / "legacy.ass", STYLES["gaming"])
    content = path.read_text(encoding="utf-8")
    assert r"\pos(" not in content


# --- Câblage pipeline / CLI / API -----------------------------------------
def test_render_plan_passes_edit_plan_and_remapped_ass(tmp_path, monkeypatch):
    import clipagent.pipeline as pipeline_module
    from clipagent.pipeline import Plan, render_plan

    captured: list[dict] = []

    def fake_render_clip(video, output, **kwargs):
        captured.append(kwargs)
        Path(output).write_bytes(b"fake")
        return Path(output)

    def fake_thumbnail(video, output, **kwargs):
        Path(output).write_bytes(b"fake")
        return Path(output)

    monkeypatch.setattr(pipeline_module, "render_clip", fake_render_clip)
    monkeypatch.setattr(pipeline_module, "render_thumbnail", fake_thumbnail)
    monkeypatch.setattr(pipeline_module, "_detect_face", lambda *a, **k: None)

    transcript = Transcript(segments=parse_srt(SRT))
    clip = Clip(index=1, start=10.0, end=40.0, title="Montage")
    plan = Plan(clips=[clip], duration=60.0)
    settings = Settings(
        style="gaming",
        burn_subtitles=True,
        camera_mode="auto",
        tighten_silences=True,
    )
    render_plan(
        plan,
        tmp_path / "source.mp4",
        settings,
        transcript=transcript,
        output_dir=tmp_path / "out",
        make_concat=False,
    )
    assert len(captured) == 1
    kwargs = captured[0]
    assert kwargs["edit_plan"] is not None
    assert kwargs["edit_plan"].needs_edit is True
    assert kwargs["face_box"] is None
    ass_path = Path(kwargs["subtitles"])
    assert ass_path.exists()
    ass_text = ass_path.read_text(encoding="utf-8")
    # les sous-titres portent le positionnement dynamique du montage
    assert r"\pos(540," in ass_text
    assert clip.edit is not None
    assert clip.edit["camera_mode"] == "auto"
    assert clip.edit["tightened"] is True
    assert clip.edit["timeline"]["cuts"] >= 1


def test_render_plan_keeps_legacy_path_for_static_style(tmp_path, monkeypatch):
    import clipagent.pipeline as pipeline_module
    from clipagent.pipeline import Plan, render_plan

    captured: list[dict] = []

    def fake_render_clip(video, output, **kwargs):
        captured.append(kwargs)
        Path(output).write_bytes(b"fake")
        return Path(output)

    monkeypatch.setattr(pipeline_module, "render_clip", fake_render_clip)
    monkeypatch.setattr(pipeline_module, "render_thumbnail", lambda *a, **k: Path(a[1]))

    transcript = Transcript(segments=parse_srt(SRT))
    clip = Clip(index=1, start=10.0, end=40.0, title="Simple")
    plan = Plan(clips=[clip], duration=60.0)
    settings = Settings(style="default", burn_subtitles=True)
    render_plan(
        plan,
        tmp_path / "source.mp4",
        settings,
        transcript=transcript,
        output_dir=tmp_path / "out",
        make_concat=False,
    )
    assert len(captured) == 1
    assert captured[0]["edit_plan"] is None
    assert clip.edit is None
    ass_text = Path(captured[0]["subtitles"]).read_text(encoding="utf-8")
    assert r"\pos(" not in ass_text
    # référentiel absolu historique conservé
    assert "0:00:10.00,0:00:15.00" in ass_text


def test_settings_env_exposes_camera_and_tighten(monkeypatch):
    monkeypatch.setenv("CLIPAGENT_CAMERA_MODE", "dynamic")
    monkeypatch.setenv("CLIPAGENT_TIGHTEN_SILENCES", "0")
    settings = Settings.from_env()
    assert settings.camera_mode == "dynamic"
    assert settings.tighten_silences is False
    explicit = Settings.from_env(camera_mode="off", tighten_silences=True)
    assert explicit.camera_mode == "off"
    assert explicit.tighten_silences is True


def test_cli_exposes_camera_mode_and_tighten_silences(monkeypatch):
    from clipagent import cli, commands

    monkeypatch.delenv("CLIPAGENT_CAMERA_MODE", raising=False)
    monkeypatch.delenv("CLIPAGENT_TIGHTEN_SILENCES", raising=False)
    parser = cli.build_parser()
    render = parser.parse_args(
        ["render", "--video", "v.mp4", "--plan", "p.json", "--camera-mode", "dynamic", "--tighten-silences"]
    )
    assert render.camera_mode == "dynamic"
    assert render.tighten_silences is True
    settings = commands.settings_from_args(render)
    assert settings.camera_mode == "dynamic"
    assert settings.tighten_silences is True

    disabled = parser.parse_args(["render", "--video", "v.mp4", "--plan", "p.json", "--no-tighten-silences"])
    assert disabled.tighten_silences is False
    assert commands.settings_from_args(disabled).tighten_silences is False

    browse = parser.parse_args(["browse", "--url", "https://kick.com/x/videos/y", "--camera-mode", "auto"])
    assert browse.camera_mode == "auto"
    assert browse.tighten_silences is None


def test_request_and_api_schema_carry_editing_fields():
    from clipagent.service import ClipRequest

    request = ClipRequest(
        url="https://kick.com/x/videos/y",
        style="gaming",
        camera_mode="dynamic",
        tighten_silences=False,
    )
    settings = request.settings()
    assert settings.camera_mode == "dynamic"
    assert settings.tighten_silences is False

    try:
        from clipagent.api.schemas import ClipJobRequest
    except Exception:  # noqa: BLE001 - dépendance API optionnelle
        pytest.skip("pydantic absent")
    payload = ClipJobRequest(url="https://kick.com/x/videos/y", camera_mode="auto", tighten_silences=True)
    assert payload.camera_mode == "auto"
    assert payload.tighten_silences is True
    with pytest.raises(Exception):
        ClipJobRequest(url="https://kick.com/x/videos/y", camera_mode="zoom")

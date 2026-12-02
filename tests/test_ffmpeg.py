from __future__ import annotations

from pathlib import Path

from clipagent.ffmpeg import (
    build_concat_command,
    build_crop_filter,
    build_cut_command,
    build_thumbnail_command,
    escape_filter_path,
    write_concat_file,
)


def test_build_cut_command_contains_expected_flags():
    command = build_cut_command(
        "ffmpeg",
        "video.mp4",
        "out.mp4",
        start=12.5,
        end=42.0,
        width=1080,
        height=1920,
        aspect="9:16",
    )
    assert command[0] == "ffmpeg"
    assert "-ss" in command and "12.500" in command
    assert "-t" in command and "29.500" in command
    video_filter = command[command.index("-vf") + 1]
    assert "scale=1080:1920" in video_filter
    assert "crop=1080:1920" in video_filter
    assert command[-1] == "out.mp4"


def test_build_cut_command_fast_uses_input_seek():
    command = build_cut_command("ffmpeg", "v.mp4", "o.mp4", start=5, end=25, fast=True)
    assert command.index("-ss") < command.index("-i")


def test_build_cut_command_embeds_subtitles():
    command = build_cut_command(
        "ffmpeg",
        "v.mp4",
        "o.mp4",
        start=0,
        end=30,
        subtitles=Path("C:/tmp/clip.srt"),
    )
    video_filter = command[command.index("-vf") + 1]
    assert "subtitles=" in video_filter
    assert "force_style" in video_filter


def test_build_crop_filter_variants():
    assert "crop=1080:1920" in build_crop_filter(1080, 1920)
    assert "(iw-ow)/2" in build_crop_filter(1080, 1920)
    # alignement vertical en haut, centrage horizontal conservé
    assert "crop=1080:1920:(iw-ow)/2:0" in build_crop_filter(1080, 1920, crop="top")
    assert "crop=1080:1920" in build_crop_filter(1080, 1920, crop="fill")


def test_escape_filter_path_handles_windows():
    escaped = escape_filter_path(r"C:\Users\oussama\clip.srt")
    assert "C\\:/Users/oussama/clip.srt" == escaped
    assert "\\[" not in escaped


def test_build_thumbnail_command():
    command = build_thumbnail_command("ffmpeg", "v.mp4", "t.jpg", timestamp=3.5)
    assert "3.500" in command
    assert command[-1] == "t.jpg"


def test_write_concat_file_and_command(tmp_path):
    clips = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    list_file = write_concat_file(clips, tmp_path / "list.txt")
    content = list_file.read_text(encoding="utf-8")
    assert content.count("file '") == 2
    command = build_concat_command("ffmpeg", list_file, tmp_path / "out.mp4")
    assert "-f" in command and "concat" in command
    assert command[-1] == str(tmp_path / "out.mp4")


def test_build_cut_command_applies_sharpen_and_enhance_once():
    command = build_cut_command("ffmpeg", "v.mp4", "o.mp4", start=0, end=10)
    vf = command[command.index("-vf") + 1]
    assert vf.count("unsharp=") == 1
    assert vf.count("eq=") == 1
    assert "flags=lanczos" in vf


def test_build_cut_command_normalizes_audio_and_supports_vignette():
    command = build_cut_command(
        "ffmpeg", "v.mp4", "o.mp4", start=0, end=10, vignette=True, audio_normalize=True
    )
    vf = command[command.index("-vf") + 1]
    assert "vignette=" in vf
    af = command[command.index("-af") + 1]
    assert "loudnorm=" in af

    no_norm = build_cut_command("ffmpeg", "v.mp4", "o.mp4", start=0, end=10, audio_normalize=False)
    assert "-af" not in no_norm


def test_build_cut_command_logo_uses_valid_filter_complex(tmp_path):
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"fake")
    command = build_cut_command("ffmpeg", "v.mp4", "o.mp4", start=0, end=10, logo=logo)
    assert "-filter_complex" in command
    fc = command[command.index("-filter_complex") + 1]
    assert "[0:v]" in fc
    assert "[1:v]scale=" in fc
    assert "[v_base][logo_s]overlay=40:40[v]" in fc
    # Les -i doivent précéder -filter_complex
    assert command.index(str(logo)) < command.index("-filter_complex")


def test_build_facecam_split_two_thirds_top_one_third_bottom():
    from clipagent.facecam import FaceBox
    from clipagent.ffmpeg import build_facecam_filter_complex

    box = FaceBox(x=927, y=469, width=353, height=251, frame_width=1280, frame_height=720)
    chain = build_facecam_filter_complex(
        1080, 1920, box, layout="cam-bottom", top_ratio=0.67
    )
    # Le cadrage haut est aligné à gauche de la webcam (x=927 -> crop_x=323) sans doublon.
    assert "crop=604:720:323:0" in chain
    assert "scale=1080:1286:" in chain
    assert "scale=1080:634:" in chain
    assert "overlay=0:1286" in chain


def test_build_facecam_cam_bottom_contain_uses_blurred_backdrop():
    from clipagent.facecam import FaceBox
    from clipagent.ffmpeg import build_facecam_filter_complex

    box = FaceBox(x=927, y=469, width=353, height=251, frame_width=1280, frame_height=720)
    chain = build_facecam_filter_complex(
        1080, 1920, box, layout="cam-bottom", top_ratio=0.66, content_fit="contain"
    )
    assert "boxblur=" in chain
    assert "force_original_aspect_ratio=decrease" in chain
    assert "crop=iw:468:0:0" in chain
    assert "overlay=0:1267" in chain

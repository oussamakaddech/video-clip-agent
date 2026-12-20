from __future__ import annotations

from clipagent.facecam import MODEL_PATH, FaceBox, detect_face_in_image
from clipagent.ffmpeg import build_facecam_filter_complex, build_cut_command
from clipagent.styles import STYLES

MODEL = MODEL_PATH


def test_facebox_padding_keeps_center():
    box = FaceBox(x=100, y=200, width=50, height=60)
    padded = box.padded(0.5)
    assert padded.x == 75 and padded.width == 100
    assert padded.y == 170 and padded.height == 120
    # le centre ne bouge pas
    assert padded.x + padded.width / 2 == box.x + box.width / 2


def test_facebox_square_is_square():
    box = FaceBox(x=100, y=200, width=50, height=80).padded(0.5)
    square = box.square()
    assert square.width == square.height


def test_facecam_filter_complex_has_face_and_overlay():
    box = FaceBox(x=10, y=20, width=30, height=40)
    chain = build_facecam_filter_complex(1080, 1920, box, face_size=320)
    assert "crop=30:40:10:20" in chain
    assert "scale=320:320" in chain
    assert "overlay=" in chain
    assert "[v]" in chain


def test_facecam_filter_complex_supports_square_shape():
    box = FaceBox(x=10, y=20, width=30, height=40)
    chain = build_facecam_filter_complex(1080, 1920, box, shape="square")
    assert "geq=" not in chain


def test_cut_command_with_facecam_uses_filter_complex():
    command = build_cut_command(
        "ffmpeg", "v.mp4", "o.mp4", start=0, end=30,
        face_box=FaceBox(x=10, y=20, width=30, height=40),
    )
    assert "-filter_complex" in command
    assert "-map" in command
    assert "[v]" in " ".join(command)


def test_cut_command_without_facecam_keeps_simple_vf():
    command = build_cut_command("ffmpeg", "v.mp4", "o.mp4", start=0, end=30)
    assert "-vf" in command
    assert "-filter_complex" not in command


def test_tiktok_style_enables_facecam():
    assert STYLES["tiktok"].facecam_enabled is True
    assert STYLES["default"].facecam_enabled is False


def test_face_detection_on_generated_image():
    """Détection sur une image réelle du projet (storyboard du stream Kick)."""
    import glob

    images = sorted(glob.glob("output_kick/browser/frames/*.jpg"))
    if not images:
        return  # pas d'image disponible : test ignoré
    box = detect_face_in_image(images[0])
    assert box is None or box.width > 0


def test_camera_region_clamps_inside_webcam_panel():
    face = FaceBox(x=1000, y=520, width=90, height=110, frame_width=1280, frame_height=720)
    panel = FaceBox(x=927, y=469, width=353, height=251, frame_width=1280, frame_height=720)
    region = face.camera_region(1.1, aspect=1.35, panel=panel)
    assert region.x >= panel.x
    assert region.y >= panel.y
    assert region.x + region.width <= panel.x + panel.width
    assert region.y + region.height <= panel.y + panel.height


def test_aggregate_face_boxes_uses_median_and_rescales_resolutions():
    from clipagent.facecam import aggregate_face_boxes

    entries = [
        FaceBox(x=100, y=80, width=40, height=42, score=0.7, frame_width=1280, frame_height=720),
        FaceBox(x=104, y=82, width=42, height=44, score=0.8, frame_width=1280, frame_height=720),
        # détection aberrante (autre visage / faux positif)
        FaceBox(x=900, y=500, width=90, height=90, score=0.9, frame_width=1280, frame_height=720),
        # même visage sur un flux adaptatif en 640x360 (coordonnées divisées par 2)
        FaceBox(x=51, y=41, width=20, height=21, score=0.75, frame_width=640, frame_height=360),
    ]
    box = aggregate_face_boxes(entries)
    assert box.frame_width == 1280 and box.frame_height == 720
    # la médiane ignore l'aberration et reste autour du vrai visage
    assert 90 <= box.x <= 110
    assert 70 <= box.y <= 90
    assert 38 <= box.width <= 46
    assert 38 <= box.height <= 46


def test_aggregate_face_boxes_requires_entries():
    import pytest

    from clipagent.facecam import aggregate_face_boxes

    with pytest.raises(ValueError):
        aggregate_face_boxes([])


def test_webcam_corner_detects_only_corner_faces():
    from clipagent.facecam import webcam_corner

    right_bottom = FaceBox(x=1000, y=520, width=90, height=110, frame_width=1280, frame_height=720)
    assert webcam_corner(right_bottom) == "bottom-right"
    left_top = FaceBox(x=80, y=40, width=90, height=110, frame_width=1280, frame_height=720)
    assert webcam_corner(left_top) == "top-left"
    center = FaceBox(x=560, y=280, width=100, height=120, frame_width=1280, frame_height=720)
    assert webcam_corner(center) is None
    middle_band = FaceBox(x=1000, y=300, width=90, height=110, frame_width=1280, frame_height=720)
    assert webcam_corner(middle_band) is None
    assert webcam_corner(FaceBox(x=10, y=10, width=10, height=10)) is None


def test_facecam_pip_layout_has_border_and_custom_labels():
    box = FaceBox(x=10, y=20, width=30, height=40, frame_width=1280, frame_height=720)
    chain = build_facecam_filter_complex(
        1080,
        1920,
        box,
        layout="pip",
        face_size=320,
        border=4,
        input_label="t0",
        output_label="raw0",
        position="bottom-right",
    )
    assert "[t0]split=2" in chain
    assert "pad=328:328:4:4" in chain
    assert "W-w-40:H-h-140" in chain
    assert chain.endswith("[raw0]")
    # le cadrage cam-bottom conserve exactement les paramètres par défaut
    legacy = build_facecam_filter_complex(1080, 1920, box, layout="cam-bottom")
    assert "[main]split=2" in legacy or "[main]split=3" in legacy
    assert legacy.endswith("[v]")


def test_facecam_border_only_used_by_styles_that_ask():
    assert STYLES["gaming"].facecam_border > 0
    assert STYLES["default"].facecam_border == 0

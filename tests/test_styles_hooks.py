from __future__ import annotations

from clipagent.hooks import (
    clean_hook,
    hook_from_transcript,
    hook_lines,
    is_rtl_language,
    resolve_hook,
)
from clipagent.models import Clip, Segment
from clipagent.styles import STYLES, get_style, style_for_language, style_names


# --- Styles ---------------------------------------------------------------
def test_styles_are_registered():
    names = style_names()
    for expected in (
        "default",
        "tiktok",
        "hormozi",
        "neon",
        "glass",
        "story",
        "streamer_pro",
        "split",
        "hype",
        "podcast",
        "clean",
        "reels",
        "streamer",
        "arabic",
    ):
        assert expected in names


def test_modern_tiktok_styles_configuration():
    hormozi = STYLES["hormozi"]
    assert hormozi.caption_mode == "karaoke"
    assert hormozi.words_per_cue == 2
    assert hormozi.subtitle.uppercase is True
    assert hormozi.pop_animation is True
    assert hormozi.hook_animation is True

    neon = STYLES["neon"]
    assert neon.caption_mode == "karaoke"
    assert neon.vignette is True
    assert neon.highlight_color == "#FF2E88"

    glass = STYLES["glass"]
    assert glass.caption_mode == "pop"
    assert glass.subtitle.border_style == 3
    assert glass.subtitle.uppercase is False

    story = STYLES["story"]
    assert story.vignette is True
    assert story.caption_mode == "karaoke"

    streamer_pro = STYLES["streamer_pro"]
    assert streamer_pro.facecam_enabled is True
    assert streamer_pro.facecam_layout == "cam-bottom"
    assert streamer_pro.caption_mode == "karaoke"

    split = STYLES["split"]
    assert split.facecam_enabled is True
    assert split.facecam_layout == "cam-bottom"
    assert split.facecam_top_ratio == 0.66
    assert split.show_subtitles is False
    assert split.hook_box_color == "#F7DF1E"


def test_get_style_falls_back_to_default():
    assert get_style("inconnu").name == "default"
    assert get_style(None).name == "default"
    assert get_style("TIKTOK").name == "tiktok"


def test_tiktok_style_has_hook_and_zoom():
    style = STYLES["tiktok"]
    assert style.hook_enabled is True
    assert style.zoom > 1.0
    assert style.hook_style.alignment == 8      # haut de l'image
    assert style.subtitle.bold is True


def test_podcast_style_has_no_hook():
    assert STYLES["podcast"].hook_enabled is False


def test_style_for_language_picks_arabic():
    assert style_for_language("ar").name == "arabic"
    assert style_for_language("ar-EG").name == "arabic"
    assert style_for_language("fr").name == "default"
    assert style_for_language("fr", "hype").name == "hype"


def test_arabic_style_is_rtl():
    assert STYLES["arabic"].is_rtl() is True
    assert STYLES["default"].is_rtl() is False


def test_ass_color_conversion():
    style = STYLES["default"].subtitle
    line = style.to_ass_style("Sub")
    assert line.startswith("Style: Sub,")
    assert "&H00FFFFFF" in line   # blanc
    assert "&H00000000" in line   # contour noir


# --- Hook -----------------------------------------------------------------
def test_clean_hook_removes_fillers_and_caps_length():
    assert clean_hook("Bonjour à tous, on va parler de ça") == "ON VA PARLER DE ÇA"
    long = "un " * 40
    assert len(clean_hook(long, max_chars=30)) <= 30


def test_clean_hook_keeps_arabic_as_is():
    text = "هل يمكن للذكاء الاصطناعي أن يقص الفيديو؟"
    assert clean_hook(text) == text


def test_clean_hook_empty():
    assert clean_hook("") == ""


def test_hook_lines_splits_short_text():
    assert hook_lines("Un hook court") == ["Un hook court"]


def test_hook_lines_splits_long_text():
    text = "Et si l'intelligence artificielle faisait tout le montage de la video"
    lines = hook_lines(text, max_chars_per_line=20)
    assert 1 < len(lines) <= 2
    # aucun mot ne doit être perdu
    assert " ".join(lines).split() == text.split()


def test_hook_lines_keeps_last_line_complete():
    lines = hook_lines("LA REPONSE TIENT EN UNE PHRASE", max_chars_per_line=21)
    assert lines == ["LA REPONSE TIENT EN", "UNE PHRASE"]


def test_hook_from_transcript_uses_clip_opening():
    segments = [
        Segment(index=1, start=0.0, end=5.0, text="Bonjour, voici le point clé du jour."),
        Segment(index=2, start=5.0, end=12.0, text="Nous avons doublé l'engagement."),
    ]
    hook = hook_from_transcript(segments, 0.0, 12.0, max_chars=40)
    assert "POINT CLÉ" in hook
    assert not hook.startswith("BONJOUR")


def test_resolve_hook_prefers_agent_hook():
    segments = [Segment(index=1, start=0.0, end=5.0, text="Phrase de début.")]
    clip = Clip(index=1, start=0.0, end=5.0, title="T", hook="Et si l'IA faisait tout ?")
    assert resolve_hook(clip, segments) == "ET SI L'IA FAISAIT TOUT ?"


def test_resolve_hook_falls_back_to_transcript():
    segments = [Segment(index=1, start=0.0, end=5.0, text="Phrase de début ici.")]
    clip = Clip(index=1, start=0.0, end=5.0, title="T")
    assert "PHRASE DE DÉBUT" in resolve_hook(clip, segments)


def test_is_rtl_language():
    assert is_rtl_language("ar") is True
    assert is_rtl_language("AR-EG") is True
    assert is_rtl_language("fr") is False
    assert is_rtl_language(None) is False


# --- Montage, caméra et emphases ------------------------------------------
def test_gaming_and_punch_styles_configuration():
    names = style_names()
    assert "gaming" in names and "punch" in names

    gaming = STYLES["gaming"]
    assert gaming.camera_mode == "auto"
    assert gaming.tighten_silences is True
    assert gaming.facecam_enabled is True
    assert gaming.facecam_layout == "cam-bottom"
    assert gaming.facecam_border > 0
    assert gaming.hook_emphasis is True
    assert gaming.hook_accent_color == "#7CFF00"
    assert gaming.caption_mode == "karaoke"

    punch = STYLES["punch"]
    assert punch.camera_mode == "auto"
    assert punch.tighten_silences is True
    assert punch.facecam_enabled is False
    assert punch.hook_emphasis is True
    assert punch.hook_accent_color == "#FF3B30"


def test_legacy_default_style_stays_static_without_tightening():
    default = STYLES["default"]
    assert default.camera_mode == "static"
    assert default.tighten_silences is False
    assert default.hook_emphasis is False
    assert STYLES["clean"].camera_mode == "static"


def test_modern_styles_declare_dynamic_camera_or_emphasis():
    assert STYLES["tiktok"].camera_mode == "auto"
    assert STYLES["tiktok"].tighten_silences is True
    assert STYLES["hormozi"].tighten_silences is True
    assert STYLES["hype"].camera_mode == "auto"
    assert STYLES["reels"].tighten_silences is True
    assert STYLES["story"].hook_emphasis is True
    assert STYLES["arabic"].hook_emphasis is False


def test_hook_emphasis_prefers_strong_word_and_late_tie():
    from clipagent.hooks import strongest_word_index

    lines = ["POURQUOI PERSONNE", "N'EN PARLE"]
    # POURQUOI et PERSONNE (mots forts) à égalité : le plus tardif gagne
    assert strongest_word_index(lines) == (0, 1)

    # un mot fort l'emporte sur les mots ordinaires
    assert strongest_word_index(["ON A DOUBLÉ", "EN UN MOIS"]) == (0, 2)
    # un chiffre l'emporte sur un mot ordinaire
    lines2 = ["UN SEUL", "100 MILLIONS"]
    digit = strongest_word_index(lines2)
    assert digit is not None
    assert lines2[digit[0]].split()[digit[1]] == "100"
    assert strongest_word_index([]) is None


def test_hook_fallback_prefers_question_or_strong_sentence():
    segments = [
        Segment(index=1, start=0.0, end=3.0, text="Alors voilà ce qui s'est passé."),
        Segment(index=2, start=3.0, end=7.0, text="Pourquoi personne n'en parle jamais ?"),
        Segment(index=3, start=7.0, end=10.0, text="C'est vraiment incroyable."),
    ]
    hook = hook_from_transcript(segments, 0.0, 10.0, max_chars=52)
    assert hook.startswith("POURQUOI")
    assert "PERSONNE" in hook
    # la ponctuation forte de la phrase est conservée dans l'accroche
    assert hook.endswith("?")


def test_hook_fallback_strips_filler_opening():
    segments = [Segment(index=1, start=0.0, end=4.0, text="Bonjour à tous, le secret est simple.")]
    hook = hook_from_transcript(segments, 0.0, 4.0, max_chars=52)
    assert not hook.startswith("BONJOUR")
    assert "SECRET" in hook

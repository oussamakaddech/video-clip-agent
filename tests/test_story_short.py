"""Tests du short « histoire » (`scripts/story_short.py`).

Logique pure uniquement : groupes de sous-titres, découpage en plans, ASS,
commandes ffmpeg. Aucune synthèse, aucun binaire, aucun réseau.
"""

from __future__ import annotations

import pytest

from scripts import story_short as story


def words(*items: tuple[float, float, str]) -> list[story.Word]:
    return [story.Word(start, end, text) for start, end, text in items]


def test_clean_caption_drops_trailing_punctuation():
    assert story.clean_caption("  New York. ") == "New York"
    assert story.clean_caption("Wait, what?!") == "Wait, what"
    assert story.clean_caption("a  b   c") == "a b c"


def test_split_words_distributes_a_multi_word_boundary():
    split = story.split_words(words((0.1, 1.39, "In 1870")))
    assert [w.text for w in split] == ["In", "1870"]
    assert split[0].start == pytest.approx(0.1)
    assert split[-1].end == pytest.approx(1.39)
    assert split[1].start == pytest.approx(split[0].end)


def test_split_words_keeps_single_words():
    source = words((0.1, 0.5, "Hello"))
    assert story.split_words(source) == source


def test_bind_punctuation_restores_original_sentence_marks():
    source = story.split_words(story.bind_punctuation(
        words((0.1, 0.4, "He"), (0.4, 0.6, "had"), (0.6, 0.9, "no"), (0.9, 1.4, "permission"),
              (1.5, 1.7, "So"), (1.7, 1.9, "did"), (1.9, 2.1, "it")),
        "He had no permission. So did it.",
    ))
    assert [w.text for w in source] == ["He", "had", "no", "permission.", "So", "did", "it."]


def test_bind_punctuation_does_not_glue_across_sentences():
    bound = story.bind_punctuation(
        words((0.1, 0.4, "permission"), (0.5, 0.7, "So")),
        "He had no permission. So",
    )
    groups = story.group_words(bound)
    assert [g.text for g in groups] == ["permission.", "So"]


def test_group_words_closes_once_min_duration_is_reached():
    source = words(
        (0.0, 0.25, "In"), (0.25, 0.55, "1870,"), (0.6, 0.8, "a"),
        (0.8, 1.0, "man"), (1.05, 1.3, "built"), (1.3, 1.5, "a"),
    )
    groups = story.group_words(source)
    assert [g.text for g in groups] == ["In 1870,", "a man built", "a"]
    assert groups[0].start == 0.0 and groups[0].end == 0.55


def test_group_words_breaks_on_punctuation():
    source = words((0.0, 0.2, "Small"), (0.2, 0.4, "pipes."), (0.5, 0.7, "Nothing"), (0.7, 0.9, "big"))
    groups = story.group_words(source)
    assert [g.text for g in groups] == ["Small pipes.", "Nothing big"]


def test_group_words_caps_word_count_and_duration():
    long_words = words(*[(i * 0.05, i * 0.05 + 0.05, f"w{i}") for i in range(8)])
    groups = story.group_words(long_words, max_words=3)
    assert max(len(g.text.split()) for g in groups) <= 3
    huge = words((0.0, 2.5, "Broadway"), (2.5, 2.6, "again"))
    assert len(story.group_words(huge, max_dur=1.9)) == 2


def test_plan_shots_frames_sum_to_scene_and_are_contiguous():
    beats = [
        story.Beat("a.jpg", "In 1870, a man built a subway under New York."),
        story.Beat("b.jpg", "He had no permission."),
    ]
    speech = [
        words(
            (0.1, 0.4, "In"), (0.4, 0.8, "1870,"), (0.9, 1.1, "a"), (1.1, 1.3, "man"),
            (1.3, 1.6, "built"), (1.6, 1.9, "a"), (1.9, 2.4, "subway"), (2.4, 2.7, "under"),
            (2.7, 2.95, "New"), (2.95, 3.3, "York."),
        ),
        words((0.1, 0.35, "He"), (0.35, 0.5, "had"), (0.5, 0.75, "no"), (0.75, 1.2, "permission.")),
    ]
    frames = [104, 40]
    shots = story.plan_shots(beats, speech, frames)
    assert story.total_frames(shots) == sum(frames)
    assert shots[0].t0 == 0.0
    for previous, current in zip(shots, shots[1:]):
        assert current.t0 == pytest.approx(previous.t1)
    assert {s.scene for s in shots} == {0, 1}
    assert all(s.frames >= 1 for s in shots)
    assert all(s.image in {"a.jpg", "b.jpg"} for s in shots)


def test_plan_shots_alternates_framings():
    beat = story.Beat("a.jpg", "one two three four five six", 0.4)
    speech = [words(*[(i * 0.3, i * 0.3 + 0.3, w) for i, w in enumerate("one two three four five six".split())])]
    shots = story.plan_shots([beat], speech, [180])
    assert len(shots) == 3
    assert shots[0].zoom == pytest.approx(1.0)
    assert shots[1].zoom > shots[0].zoom
    assert shots[0].text == "one two"
    assert all(s.px == pytest.approx(0.4) for s in shots)


def test_plan_shots_short_scene_single_shot():
    beat = story.Beat("a.jpg", "Wait.", 0.5)
    shots = story.plan_shots([beat], [words((0.0, 0.2, "Wait."))], [3])
    assert len(shots) == 1 and shots[0].frames == 3 and shots[0].text == "Wait"


def test_plan_shots_rejects_mismatch():
    with pytest.raises(ValueError):
        story.plan_shots([story.Beat("a.jpg", "x")], [], [10])


def test_build_ass_has_one_dialogue_per_shot_and_escaped_text():
    beats = [story.Beat("a.jpg", "In 1870, a man built a subway under New York {x}.")]
    speech = [words(*[(i * 0.3, i * 0.3 + 0.3, w) for i, w in enumerate(
        "In 1870, a man built a subway under New York {x}.".split())])]
    shots = story.plan_shots(beats, speech, [120])
    ass = story.build_ass(shots, credit="KICK MOMENTS", total=4.0)
    assert ass.count("Dialogue: 1,") == len(shots)
    assert ass.count("Dialogue: 2,") == 1
    assert "KICK MOMENTS" in ass
    assert "Montserrat ExtraBold" in ass
    assert f"\\pos({story.W // 2},{story.SUB_Y})" in ass
    assert "{" not in "".join(
        line.split("}", 1)[1] for line in ass.splitlines() if line.startswith("Dialogue: 1,")
    )
    assert "\\N" in ass or "In 1870" in ass


def test_build_scene_command_quantizes_frames_and_repeats_image():
    shots = [
        story.Shot(0, "a.jpg", "In 1870", 0.0, 0.5, 15, zoom=1.0, px=0.5, py=0.44, drift=0.03),
        story.Shot(0, "a.jpg", "a man", 0.5, 1.1, 18, zoom=1.14, px=0.5, py=0.40, drift=0.06),
    ]
    command = story.build_scene_command(shots, "scene.mp4", ffmpeg="ffmpeg", fps=30)
    assert command.count("-loop") == 2
    assert command.count("a.jpg") == 2
    assert "trim=end_frame=15" in command[command.index("-filter_complex") + 1]
    assert "trim=end_frame=18" in command[command.index("-filter_complex") + 1]
    assert "concat=n=2" in command[command.index("-filter_complex") + 1]
    assert command[command.index("-frames:v") + 1] == "33"
    assert f"crop={round(story.W / 1.14)}:{round(story.H / 1.14)}" in command[command.index("-filter_complex") + 1]


def test_build_voice_command_pads_each_track():
    command = story.build_voice_command(["vo_00.mp3", "vo_01.mp3"], [2.0, 1.5], "voice.wav")
    graph = command[command.index("-filter_complex") + 1]
    assert graph.count("apad=whole_dur=") == 2
    assert "atrim=duration=2.0000" in graph and "atrim=duration=1.5000" in graph
    assert "concat=n=2:v=0:a=1" in graph
    assert command[-1] == "voice.wav"


def test_build_final_command_uses_fonts_and_concat(tmp_path):
    list_file = tmp_path / "concat.txt"
    command = story.build_final_command(
        list_file, "voice.wav", "C:\\work\\story.ass", "out.mp4",
        fonts="C:\\work\\fonts", ffmpeg="ffmpeg",
    )
    assert command[command.index("-f") + 1] == "concat"
    vf = command[command.index("-vf") + 1]
    assert "subtitles=" in vf and "fontsdir=" in vf
    assert "C\\:/work/story.ass" in vf
    assert "loudnorm" in command[command.index("-af") + 1]
    assert command[-1] == "out.mp4"

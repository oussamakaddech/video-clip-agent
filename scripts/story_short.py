"""Short « histoire » : voix off + une image par phrase + sous-titres mot à mot.

Quatrième format de short, calqué sur `youtube.com/shorts/zlslOG99XNA`
(« Why They Put Tires on a Train », 73 s, 24 M de vues) : ce n'est ni un extrait
de VOD (`gta6_style.py`), ni un montage scripté sur vidéo (`gta6_short.py`), ni
un édit paroles (`lyric_edit.py`). C'est un **court métrage illustré** :

- une voix off (edge-tts, neurale) raconte une histoire en ~20 phrases ;
- **une image par phrase** (générée), découpée en plans de ~0,8 s par une
  coupe à chaque groupe de 1 à 3 mots ;
- **les sous-titres sont le montage** : un groupe de mots reste affiché
  exactement le temps de son plan, en blanc, Montserrat ExtraBold, contour noir,
  centré à y=1500 (juste au-dessus de l'interface TikTok/Shorts) ;
- chaque plan est un recadrage différent de son image (large, serré, dérive
  latérale) : la coupe franche fait le rythme, comme dans la référence.

Principe : **la voix commande le montage**. Chaque phrase est synthétisée avec
ses frontières de mots (`WordBoundary`), la durée réelle devient celle de la
scène, et les plans sont découpés sur les débuts de groupes de mots. Rien ne
peut se désynchroniser : le timeline est calculé après la synthèse.

    python scripts/story_short.py --spec story.json --out short.mp4

Le fichier de spec (chemins d'image relatifs au JSON) :

    {
      "voice": "en-US-AndrewNeural",
      "rate": "-2%",
      "credit": "KICK MOMENTS",
      "fonts": "output/story/fonts",
      "scenes": [
        {"image": "../img/s01.jpg", "text": "In 1870, a man built a subway ...",
         "focus": 0.5}
      ]
    }

`focus` (0 → 1, défaut 0,5) est le centre horizontal du sujet dans l'image :
un sujet à gauche se cadre avec 0,3, à droite avec 0,7.

Dépendances différées (`edge_tts`, `av`) : les fonctions pures
(`group_words`, `plan_shots`, `build_ass`, `build_scene_command`,
`build_voice_command`, `build_final_command`) se testent sans réseau ni binaire.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from gta6_style import esc, ts, wrap  # noqa: E402

W, H, FPS = 1080, 1920, 30
SW, SH = 1620, 2880          # espace de travail des recadrages (1,5 x la sortie)

WHITE = "&H00FFFFFF"
BLACK = "&H00000000"

FONT = "Montserrat ExtraBold"
SUB_SIZE = 108
SUB_Y = 1500                  # au-dessus de l'interface TikTok / Shorts
SUB_OUTLINE = 12
MAX_CHARS = 13                # caractères par ligne de sous-titre
CREDIT_Y = 178
CREDIT_SIZE = 38
CREDIT_X = 1016

MAX_WORDS = 3                 # mots par groupe de sous-titre
MIN_DUR = 0.5                 # durée minimale d'un groupe de 2 mots (s)
MAX_DUR = 1.9                 # au-delà, on coupe le groupe (s)
GAP = 0.18                    # respiration après chaque phrase (s)

# Recadrage de chaque plan (zoom, décalage vertical, dérive horizontale) :
# alterne large / serré pour que deux plans successifs de la même image
# diffèrent visiblement, comme des plans différents. Le point de mire vertical
# est bas (0,58) : les personnages sont dans la moitié basse de l'image.
FRAMING = (
    (1.00, 0.00, 0.03),
    (1.12, -0.05, 0.06),
    (1.00, 0.03, -0.03),
    (1.06, -0.02, -0.06),
)
FOCUS_Y = 0.58


@dataclass
class Word:
    """Un mot reconnu par la synthèse (secondes relatives au début du WAV)."""

    start: float
    end: float
    text: str


@dataclass
class Group:
    """Un groupe de mots = un sous-titre = un plan."""

    start: float
    end: float
    text: str


@dataclass
class Beat:
    """Une phrase : son image, son texte, son point de mire."""

    image: str
    text: str
    focus: float = 0.5


@dataclass
class Shot:
    """Un plan résolu : cadrage, durée en images, horodatage global."""

    scene: int
    image: str
    text: str
    t0: float
    t1: float
    frames: int
    zoom: float = 1.0
    px: float = 0.5
    py: float = FOCUS_Y
    drift: float = 0.0


# --- Construction pure (testable sans réseau ni binaire) --------------------

def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return min(high, max(low, float(value)))


def clean_caption(text: str) -> str:
    """Texte du sous-titre : sans ponctuation finale, espaces normalisés."""
    return " ".join(str(text).split()).rstrip(".,!?;:").strip()


def split_words(words: list[Word]) -> list[Word]:
    """Coupe les frontières qui portent plusieurs mots (« In 1870 »).

    edge-tts renvoie parfois « In 1870 » comme un seul jeton de 1,3 s ; on
    répartit sa durée au prorata des caractères pour que le sous-titre reste un
    ou deux mots à l'écran.
    """
    out: list[Word] = []
    for word in words:
        parts = word.text.split()
        if len(parts) <= 1:
            out.append(word)
            continue
        span = max(word.end - word.start, 0.05)
        total = sum(len(part) for part in parts)
        cursor = word.start
        for part in parts:
            length = span * len(part) / total
            out.append(Word(cursor, cursor + length, part))
            cursor += length
    return out


def bind_punctuation(words: list[Word], text: str) -> list[Word]:
    """Rattache à chaque mot sa ponctuation d'origine (« permission » → « permission. »).

    `WordBoundary` renvoie des jetons sans ponctuation : sans ce rattachement,
    un sous-titre enjamberait la fin de phrase (« permission So »).
    """
    lower = str(text).lower()
    cursor = 0
    out: list[Word] = []
    for word in words:
        token = word.text.lower()
        start = lower.find(token, cursor)
        if start < 0:
            out.append(word)
            continue
        stop = start + len(token)
        while stop < len(text) and text[stop] in ".,!?;:":
            stop += 1
        out.append(Word(word.start, word.end, text[start:stop].strip()))
        cursor = stop
    return out


def group_words(
    words: list[Word],
    *,
    max_words: int = MAX_WORDS,
    min_dur: float = MIN_DUR,
    max_dur: float = MAX_DUR,
) -> list[Group]:
    """Regroupe les mots en étiquettes de 1 à 3 mots (durée ~0,5 à 1,9 s).

    Un groupe se ferme dès qu'il fait `max_words`, qu'il atteint `max_dur`, que
    le mot ajouté porte une ponctuation, ou qu'il a au moins deux mots et
    dépasse `min_dur`.
    """
    groups: list[Group] = []
    current: list[Word] = []
    for word in words:
        current.append(word)
        duration = current[-1].end - current[0].start
        text = " ".join(item.text for item in current)
        closed = (
            len(current) >= max_words
            or duration >= max_dur
            or word.text.strip().endswith((".", "!", "?", ",", ";", ":"))
            or (len(current) >= 2 and duration >= min_dur)
        )
        if closed:
            groups.append(Group(current[0].start, current[-1].end, text))
            current = []
    if current:
        groups.append(Group(current[0].start, current[-1].end, " ".join(w.text for w in current)))
    return groups


def plan_shots(
    beats: list[Beat],
    words: list[list[Word]],
    frames: list[int],
    *,
    fps: int = FPS,
    max_words: int = MAX_WORDS,
    min_dur: float = MIN_DUR,
    max_dur: float = MAX_DUR,
) -> list[Shot]:
    """Découpe chaque scène en plans calés sur les groupes de mots.

    `frames[i]` est la durée de la scène i en images (la voix commande).
    Les bornes de plans sont quantifiées à l'image et somment exactement à la
    durée de la scène : aucun décalage cumulé.
    """
    if not (len(beats) == len(words) == len(frames)):
        raise ValueError("une liste de mots et une durée par scène attendues")
    shots: list[Shot] = []
    cursor = 0
    for scene, (beat, beat_words, total) in enumerate(zip(beats, words, frames)):
        total = int(total)
        if total <= 0:
            raise ValueError(f"scène {scene} sans image")
        groups = group_words(
            beat_words, max_words=max_words, min_dur=min_dur, max_dur=max_dur
        )
        if not groups or total <= len(groups):
            # trop court pour plusieurs plans (ou aucun mot détecté) : un seul plan
            text = " ".join(g.text for g in groups) or beat.text
            groups = [Group(0.0, total / fps, text)]
        cuts = [0]
        for j in range(1, len(groups)):
            raw = round(groups[j].start * fps)
            highest = total - (len(groups) - j)
            cuts.append(min(highest, max(cuts[-1] + 1, raw)))
        cuts.append(total)
        for index, group in enumerate(groups):
            length = cuts[index + 1] - cuts[index]
            number = len(shots)
            zoom, dpy, drift = FRAMING[number % len(FRAMING)]
            shots.append(
                Shot(
                    scene=scene,
                    image=beat.image,
                    text=clean_caption(group.text) or clean_caption(beat.text),
                    t0=cursor / fps,
                    t1=(cursor + length) / fps,
                    frames=length,
                    zoom=zoom,
                    px=_clamp(beat.focus),
                    py=_clamp(FOCUS_Y + dpy, 0.15, 0.85),
                    drift=drift,
                )
            )
            cursor += length
    return shots


def total_frames(shots: list[Shot]) -> int:
    return sum(shot.frames for shot in shots)


def build_ass(
    shots: list[Shot],
    *,
    credit: str = "",
    total: float | None = None,
    font: str = FONT,
) -> str:
    """ASS du court métrage : un sous-titre par plan + crédit constant."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Word,{font},{SUB_SIZE},{WHITE},{WHITE},{BLACK},&H00000000,0,0,0,0,100,100,0,0,1,{SUB_OUTLINE},0,5,40,40,0,1
Style: Credit,{font},{CREDIT_SIZE},{WHITE},{WHITE},{BLACK},&H00000000,0,0,0,0,100,100,1,0,1,5,0,9,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for shot in shots:
        lines = wrap(shot.text, MAX_CHARS, max_lines=2)
        text = "\\N".join(esc(line) for line in lines) if lines else esc(shot.text)
        events.append(
            f"Dialogue: 1,{ts(shot.t0)},{ts(shot.t1)},Word,,0,0,0,,"
            f"{{\\pos({W // 2},{SUB_Y})}}{text}"
        )
    end = total if total is not None else (shots[-1].t1 if shots else 0.0)
    if credit:
        events.append(
            f"Dialogue: 2,{ts(0)},{ts(end)},Credit,,0,0,0,,"
            f"{{\\an9\\pos({CREDIT_X},{CREDIT_Y})\\alpha&H50&}}{esc(credit)}"
        )
    return header + "\n".join(events) + "\n"


def window_duration(shots: list[Shot], *, fps: int = FPS) -> float:
    return total_frames(shots) / fps


def build_scene_command(
    shots: list[Shot],
    out: str | Path,
    *,
    ffmpeg: str = "ffmpeg",
    crf: int = 18,
    fps: int = FPS,
) -> list[str]:
    """Commande ffmpeg d'une scène : un plan par groupe de mots, même image.

    Chaque plan est lu en boucle (`-loop 1`) le temps de ses images, recadré
    dans l'espace 1620x2880 (large / serré / dérive), quantifié à l'image
    (`trim=end_frame`) puis concaténé : la somme des plans vaut exactement la
    durée de la scène.
    """
    if not shots:
        raise ValueError("scène sans plan")
    command = [ffmpeg, "-y", "-v", "error"]
    for shot in shots:
        command += [
            "-loop", "1",
            "-framerate", str(fps),
            "-t", f"{shot.frames / fps + 0.25:.3f}",
            "-i", str(shot.image),
        ]
    graph: list[str] = []
    for index, shot in enumerate(shots):
        cw = max(2, round(W / shot.zoom))
        ch = max(2, round(H / shot.zoom))
        x0 = _clamp((shot.px * SW - cw / 2) / max(1, SW - cw))
        y0 = _clamp((shot.py * SH - ch / 2) / max(1, SH - ch))
        graph.append(
            f"[{index}:v]scale={SW}:{SH}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={SW}:{SH},"
            f"crop={cw}:{ch}:"
            f"x='(in_w-{cw})*clip({x0:.4f}+{shot.drift:.4f}*t,0,1)':"
            f"y='(in_h-{ch})*clip({y0:.4f},0,1)',"
            f"scale={W}:{H}:flags=lanczos,setsar=1,fps={fps},"
            f"trim=end_frame={shot.frames},setpts=PTS-STARTPTS[v{index}]"
        )
    graph.append(
        "".join(f"[v{index}]" for index in range(len(shots)))
        + f"concat=n={len(shots)}:v=1:a=0,format=yuv420p[out]"
    )
    command += [
        "-filter_complex", ";".join(graph),
        "-map", "[out]",
        "-frames:v", str(sum(shot.frames for shot in shots)),
        "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", str(fps),
        str(out),
    ]
    return command


def build_voice_command(
    tracks: list[str | Path],
    lengths: list[float],
    out: str | Path,
    *,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    """Assemble la voix off : chaque phrase, puis son silence, sur le timeline."""
    if len(tracks) != len(lengths):
        raise ValueError("une durée par piste attendue")
    command = [ffmpeg, "-y", "-v", "error"]
    for track in tracks:
        command += ["-i", str(track)]
    graph: list[str] = []
    for index, length in enumerate(lengths):
        graph.append(
            f"[{index}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"apad=whole_dur={length:.4f},atrim=duration={length:.4f},"
            f"asetpts=PTS-STARTPTS[p{index}]"
        )
    graph.append(
        "".join(f"[p{index}]" for index in range(len(tracks)))
        + f"concat=n={len(tracks)}:v=0:a=1[aout]"
    )
    command += [
        "-filter_complex", ";".join(graph),
        "-map", "[aout]", "-c:a", "pcm_s16le", "-ar", "48000",
        str(out),
    ]
    return command


def filter_path(path: str | Path) -> str:
    """Chemin utilisable dans une option de filtre ffmpeg (sous-titres, fontsdir)."""
    return str(path).replace("\\", "/").replace(":", "\\:")


def build_final_command(
    list_file: str | Path,
    voice: str | Path,
    ass: str | Path,
    out: str | Path,
    *,
    fonts: str | Path | None = None,
    ffmpeg: str = "ffmpeg",
    crf: int = 19,
) -> list[str]:
    """Concatène les scènes, incruste les sous-titres, ajoute la voix."""
    subtitles = f"subtitles='{filter_path(ass)}'"
    if fonts:
        subtitles += f":fontsdir='{filter_path(fonts)}'"
    return [
        ffmpeg, "-y", "-v", "error",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-i", str(voice),
        "-vf", subtitles,
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-shortest", "-movflags", "+faststart",
        str(out),
    ]


# --- Synthèse vocale et rendu ---------------------------------------------

async def _synth_async(text: str, voice: str, rate: str, out: Path) -> list[Word]:
    import edge_tts  # différé : le test des fonctions pures n'en dépend pas

    communicate = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    words: list[Word] = []
    buffer = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buffer += chunk["data"]
        elif chunk["type"] == "WordBoundary":
            start = chunk["offset"] / 1e7
            words.append(
                Word(start, start + chunk["duration"] / 1e7, str(chunk["text"]).strip())
            )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(buffer))
    return words


def audio_seconds(path: str | Path) -> float:
    """Durée d'un fichier audio (av, sans binaire externe)."""
    import av  # différé

    with av.open(str(path)) as container:
        if container.duration:
            return float(container.duration / av.time_base)
        return 0.0


def synth(text: str, out: Path, *, voice: str, rate: str) -> tuple[list[Word], float]:
    """Synthétise une phrase (edge-tts) et renvoie ses mots + sa durée."""
    words = split_words(
        bind_punctuation(asyncio.run(_synth_async(text, voice, rate, out)), text)
    )
    return words, audio_seconds(out)


def render(
    spec: dict,
    out: str | Path,
    *,
    base: str | Path,
    work: str | Path | None = None,
    ffmpeg: str = "ffmpeg",
) -> Path:
    """Monte le court métrage décrit par `spec` (voir la doc du module)."""
    raw = spec.get("scenes") or []
    if not raw:
        raise SystemExit("spec sans scènes")
    base = Path(base).resolve()
    work = Path(work).resolve() if work else Path(out).with_suffix("").resolve()
    work.mkdir(parents=True, exist_ok=True)
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    voice = str(spec.get("voice", "en-US-AndrewNeural"))
    rate = str(spec.get("rate", "+0%"))
    beats: list[Beat] = []
    for item in raw:
        image = Path(str(item["image"]))
        if not image.is_absolute():
            image = (base / image).resolve()
        if not image.exists():
            raise SystemExit(f"image introuvable : {image}")
        beats.append(Beat(str(image), str(item["text"]), _clamp(item.get("focus", 0.5))))

    words: list[list[Word]] = []
    tracks: list[Path] = []
    durations: list[float] = []
    for index, beat in enumerate(beats):
        path = work / f"vo_{index:02d}.mp3"
        beat_words, seconds = synth(beat.text, path, voice=voice, rate=rate)
        if seconds <= 0:
            raise SystemExit(f"voix illisible : {path}")
        words.append(beat_words)
        tracks.append(path)
        durations.append(seconds)
        print(f"  {index + 1:>2}. {seconds:5.2f}s {len(beat_words):>2} mots  {beat.text}")

    frames = [max(1, round((seconds + GAP) * FPS)) for seconds in durations]
    shots = plan_shots(beats, words, frames)
    total = window_duration(shots)
    print(f"montage : {len(beats)} scènes, {len(shots)} plans, {total:.2f}s")

    ass = work / "story.ass"
    ass.write_text(
        build_ass(shots, credit=str(spec.get("credit", "")), total=total),
        encoding="utf-8",
    )

    voice_wav = work / "voice.wav"
    subprocess.run(
        build_voice_command(tracks, [n / FPS for n in frames], voice_wav, ffmpeg=ffmpeg),
        check=True,
    )

    clips: list[str] = []
    for scene in range(len(beats)):
        scene_shots = [shot for shot in shots if shot.scene == scene]
        clip = (work / f"scene_{scene:02d}.mp4").resolve()
        subprocess.run(
            build_scene_command(scene_shots, clip, ffmpeg=ffmpeg),
            check=True,
        )
        clips.append(clip.as_posix())
        print(f"  scène {scene + 1:>2}/{len(beats)} : {len(scene_shots)} plan(s)")

    list_file = work / "concat.txt"
    list_file.write_text(
        "\n".join(f"file '{clip}'" for clip in clips) + "\n", encoding="utf-8"
    )
    fonts = spec.get("fonts")
    fonts_dir = None
    if fonts:
        fonts_dir = Path(fonts)
        if not fonts_dir.is_absolute():
            fonts_dir = (ROOT / fonts_dir).resolve()

    subprocess.run(
        build_final_command(
            list_file, voice_wav, ass, out, fonts=fonts_dir, ffmpeg=ffmpeg
        ),
        check=True,
    )
    print(out)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Monte un short « histoire » (voix off + images + sous-titres mot à mot).")
    parser.add_argument("--spec", required=True, help="fichier JSON du short")
    parser.add_argument("--out", required=True)
    parser.add_argument("--work", help="dossier de travail (voix, scènes, ASS)")
    parser.add_argument("--ffmpeg", default=None)
    args = parser.parse_args(argv)

    ffmpeg = args.ffmpeg
    if not ffmpeg:
        import compat

        ffmpeg = compat.resolve_tool("ffmpeg") or "ffmpeg"
    spec_path = Path(args.spec).resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    render(spec, args.out, base=spec_path.parent, work=args.work, ffmpeg=ffmpeg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

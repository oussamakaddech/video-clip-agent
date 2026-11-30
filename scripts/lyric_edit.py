"""Édit « paroles » façon TikTok : un mot à la fois, plein cadre, sur la voix.

La référence (`tiktok.com/@travitoeditz3500/video/7711093492600114464`) n'est pas
un extrait de VOD : c'est un montage de plans cinématiques de GTA 6 avec, au
centre, **un mot de la chanson à la fois** — gros, rose, semi-transparent — qui
change sur la voix. Un carton « TRAVI$ SCOTT » traverse la fin du premier mot.

Ce module construit le même objet :

    python scripts/lyric_edit.py --spec lyrics.json --out clip.mp4

Le fichier de spec :

    {
      "audio": "…\\\\hook.wav",
      "audio_start": 0,
      "duration": 18.47,
      "title": "TRAVI$ SCOTT",
      "credit": "GTA VI · Rockstar Games  ·  Burn This Shit Down · Travis Scott",
      "words": [{"text": "YOU", "start": 0.05}, {"text": "TOO", "start": 0.32}],
      "shots": [{"source": "…\\\\t2_4k.mp4", "start": 35.0, "end": 36.4,
                 "focus": 0.5, "bars": 0.10}]
    }

Les temps des mots sont **relatifs au segment audio** (0 = début du clip). Un mot
s'affiche jusqu'au début du suivant : c'est la voix qui décide, pas une durée
fixe. Les plans sont posés bout à bout ; si le total ne couvre pas la durée, le
dernier plan est allongé dans sa source (jamais d'image figée).

`bars` est la hauteur des bandes noires de la source, en fraction de la hauteur
(0,10 pour un trailer 2.22:1 dans un cadre 16:9). Elles sont retirées **avant**
le recadrage 9:16, sinon elles restent dans le cadre.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from gta6_style import esc, ts  # noqa: E402

W, H = 1080, 1920
FPS = 30

PINK = "&H00D5B6FF"      # #FFB6D5
WHITE = "&H00FFFFFF"
BLACK = "&H00000000"

WORD_Y = 1040            # centre du mot (≈ 54 % de la hauteur, comme la réf.)
TITLE_Y = 520
CREDIT_Y = 1812
BASE_SIZE = 500          # taille max d'un mot court (« TO » ≈ 50 % de la largeur)
FIT_WIDTH = 1000         # largeur utile du cadre
MIN_WORD = 0.10
WORD_FONT = "Arial Black"

# Largeur d'encre de chaque capitale, en em, mesurée sur le rendu libass
# (`scripts/lyric_edit.py` → calibration Arial Black, fs=200).
WIDTHS = {
    "A": 0.550, "B": 0.470, "C": 0.495, "D": 0.470, "E": 0.430, "F": 0.390, "G": 0.520,
    "H": 0.490, "I": 0.160, "J": 0.410, "K": 0.540, "L": 0.405, "M": 0.570, "N": 0.490,
    "O": 0.525, "P": 0.430, "Q": 0.545, "R": 0.500, "S": 0.460, "T": 0.480, "U": 0.490,
    "V": 0.550, "W": 0.710, "X": 0.550, "Y": 0.550, "Z": 0.485, "'": 0.190,
}
TRACKING = 0.069        # interlettre, en em (mesuré entre deux capitales)
DEFAULT_WIDTH = 0.550   # chiffres, ponctuation, symboles


@dataclass
class Word:
    text: str
    start: float
    end: float = 0.0

    @property
    def label(self) -> str:
        return self.text.strip().upper()


@dataclass
class Shot:
    source: str
    start: float
    end: float
    focus: float = 0.5
    bars: float = 0.0

    @property
    def window(self) -> float:
        return max(0.0, float(self.end) - float(self.start))


@dataclass
class PlacedShot:
    shot: Shot
    at: float
    length: float

    @property
    def until(self) -> float:
        return self.at + self.length


# --- Logique pure -----------------------------------------------------------

def text_units(text: str) -> float:
    """Largeur d'un mot en em (encre des capitales + interlettre)."""
    letters = str(text).strip().upper()
    if not letters:
        return 0.0
    total = sum(WIDTHS.get(char, DEFAULT_WIDTH) for char in letters)
    return total + TRACKING * (len(letters) - 1)


def fit_size(text: str, *, base: int = BASE_SIZE, width: int = FIT_WIDTH) -> int:
    """Taille de police pour que le mot tienne dans `width` pixels.

    La largeur vient de la table mesurée (pas d'une moyenne) : « BURN » est
    bien plus large que « IT » à nombre de lettres égal.
    """
    units = text_units(text)
    if units <= 0:
        return base
    return int(min(base, width / units))


def plan_words(words: list[Word], duration: float, *, minimum: float = MIN_WORD) -> list[Word]:
    """Ordonne, borne et cadence les mots : chacun dure jusqu'au suivant."""
    kept = [w for w in words if w.label and 0.0 <= float(w.start) < duration]
    kept.sort(key=lambda w: float(w.start))
    planned: list[Word] = []
    for index, word in enumerate(kept):
        start = float(word.start)
        following = float(kept[index + 1].start) if index + 1 < len(kept) else duration
        end = float(word.end) if word.end and float(word.end) > start else following
        end = min(end, following, duration)
        if end - start < minimum:
            end = min(start + minimum, duration)
        planned.append(Word(word.text, start, end))
    return planned


def plan_shots(shots: list[Shot], duration: float) -> list[PlacedShot]:
    """Pose les plans bout à bout et couvre exactement `duration`."""
    if not shots:
        raise ValueError("aucun plan à monter")
    placed: list[PlacedShot] = []
    cursor = 0.0
    for shot in shots:
        if cursor >= duration - 1e-6:
            break
        length = min(shot.window, duration - cursor)
        if length <= 0:
            continue
        placed.append(PlacedShot(shot, cursor, length))
        cursor += length
    if not placed:
        raise ValueError("aucun plan utilisable")
    missing = duration - cursor
    if missing > 1e-3:
        last = placed[-1]
        # On allonge le dernier plan dans sa source plutôt que de figer l'image.
        extra = min(missing, max(0.0, last.shot.window - last.length))
        last.length += extra
        cursor += extra
    if duration - cursor > 0.5:
        raise ValueError(
            f"les plans couvrent {cursor:.2f} s sur {duration:.2f} s : "
            "ajouter des plans ou allonger les fenêtres"
        )
    return placed


def build_ass(
    words: list[Word],
    *,
    title: str = "",
    credit: str = "",
    title_from: float = 0.0,
    title_to: float = 0.0,
    title_size: int = 100,
    total: float = 0.0,
) -> str:
    """ASS : un événement par mot + carton de titre + crédit discret."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Word,{WORD_FONT},{BASE_SIZE},{PINK},{PINK},{BLACK},&H7F000000,-1,0,0,0,100,100,0,0,1,0,7,5,0,0,0,1
Style: Title,{WORD_FONT},100,{WHITE},{WHITE},{WHITE},{BLACK},-1,0,0,0,100,100,14,0,1,2,0,5,40,40,0,1
Style: Credit,Century Gothic,26,{WHITE},{WHITE},{BLACK},&H7F000000,0,0,0,0,100,100,4,0,1,0,0,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for word in words:
        size = fit_size(word.label)
        events.append(
            f"Dialogue: 1,{ts(word.start)},{ts(word.end)},Word,,0,0,0,,"
            f"{{\\pos({W // 2},{WORD_Y})\\fs{size}\\alpha&H1E&\\fad(45,0)"
            f"\\fscx106\\fscy106\\t(0,90,\\fscx100\\fscy100)\\be1}}{esc(word.label)}"
        )
    if title and title_to > title_from:
        # Lettres creuses : contour seul, comme le carton « TRAVI$ SCOTT ».
        events.append(
            f"Dialogue: 2,{ts(title_from)},{ts(title_to)},Title,,0,0,0,,"
            f"{{\\pos({W // 2},{TITLE_Y})\\fs{int(title_size)}\\1a&HFF&\\4a&H70&\\shad2\\fad(160,200)}}{esc(title)}"
        )
    if credit and total > 0:
        events.append(
            f"Dialogue: 3,{ts(0.0)},{ts(total)},Credit,,0,0,0,,"
            f"{{\\pos({W // 2},{CREDIT_Y})\\alpha&H70&\\fad(400,600)}}{esc(credit)}"
        )
    return header + "\n".join(events) + "\n"


def _focus(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


def _bars(value: float) -> float:
    """Bandes noires (letterbox) d'une source, en fraction de la hauteur."""
    return min(0.45, max(0.0, float(value)))


def build_command(
    shots: list[PlacedShot],
    ass_path: str | Path,
    audio: str | Path,
    audio_start: float,
    duration: float,
    out_path: str | Path,
    *,
    ffmpeg: str = "ffmpeg",
    crf: int = 18,
    fade_in: float = 0.25,
) -> list[str]:
    """N plans recadrés 9:16 + la piste audio du segment, en une passe."""
    if not shots:
        raise ValueError("aucun plan à monter")
    sub = str(ass_path).replace("\\", "/").replace(":", "\\:")

    command = [ffmpeg, "-y", "-v", "error"]
    for placed in shots:
        command += [
            "-ss", f"{placed.shot.start:.3f}",
            "-t", f"{placed.length:.3f}",
            "-i", placed.shot.source,
        ]
    audio_index = len(shots)
    command += ["-ss", f"{audio_start:.3f}", "-t", f"{duration:.3f}", "-i", str(audio)]

    graph: list[str] = []
    for index, placed in enumerate(shots):
        focus = _focus(placed.shot.focus)
        bars = _bars(placed.shot.bars)
        # Une source cinéma est souvent letterboxée : on retire les bandes
        # AVANT le 9:16, sinon elles restent dans le cadre.
        band = (
            f"crop=iw:ih*(1-2*{bars:.5f}):0:ih*{bars:.5f},"
            if bars > 0
            else ""
        )
        graph.append(
            f"[{index}:v]{band}crop=ih*9/16:ih:(iw-ih*9/16)*{focus:.4f}:0,"
            f"scale={W}:{H}:flags=lanczos,setsar=1,fps={FPS}[v{index}]"
        )
    video_inputs = "".join(f"[v{index}]" for index in range(len(shots)))
    graph.append(f"{video_inputs}concat=n={len(shots)}:v=1:a=0[vc]")
    fade_at = max(0.0, duration - 0.5)
    # Sans fondu d'entrée, la première image est déjà pleine : c'est la
    # vignette que TikTok affiche (une ouverture noire la rendrait noire).
    fade_in = max(0.0, float(fade_in))
    opening = f"fade=t=in:st=0:d={fade_in:.3f}," if fade_in > 0 else ""
    graph.append(
        f"[vc]eq=saturation=1.16:contrast=1.06:brightness=0.01,"
        f"colorbalance=rh=0.05:bh=-0.02,"
        f"vignette=PI/6,{opening}fade=t=out:st={fade_at:.3f}:d=0.5,"
        f"subtitles='{sub}'[vo]"
    )
    graph.append(
        f"[{audio_index}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"loudnorm=I=-14:TP=-1.5:LRA=11,"
        f"afade=t=out:st={fade_at:.3f}:d=0.5[aout]"
    )

    command += [
        "-filter_complex", ";".join(graph),
        "-map", "[vo]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out_path),
    ]
    return command


# --- Rendu ------------------------------------------------------------------

def render(spec: dict, out: str | Path, *, work: str | Path | None = None, ffmpeg: str = "ffmpeg") -> Path:
    """Monte l'édit décrit par `spec`."""
    duration = float(spec["duration"])
    audio = str(spec["audio"])
    audio_start = float(spec.get("audio_start", 0.0))

    words = [
        Word(str(item.get("text", "")), float(item["start"]), float(item.get("end", 0.0)))
        for item in spec.get("words") or []
    ]
    shots = [
        Shot(
            str(item["source"]),
            float(item["start"]),
            float(item["end"]),
            _focus(item.get("focus", 0.5)),
            _bars(item.get("bars", 0.0)),
        )
        for item in spec.get("shots") or []
    ]

    planned_words = plan_words(words, duration)
    placed = plan_shots(shots, duration)

    out = Path(out)
    work = Path(work) if work else out.with_suffix("")
    work.mkdir(parents=True, exist_ok=True)

    title = str(spec.get("title", ""))
    credit = str(spec.get("credit", ""))
    title_from = float(spec.get("title_from", 0.0))
    title_to = float(spec.get("title_to", 0.0))
    title_size = int(spec.get("title_size", 100))
    fade_in = float(spec.get("fade_in", 0.25))

    ass_path = work / "lyrics.ass"
    ass_path.write_text(
        build_ass(
            planned_words,
            title=title,
            credit=credit,
            title_from=title_from,
            title_to=title_to,
            title_size=title_size,
            total=duration,
        ),
        encoding="utf-8",
    )
    command = build_command(
        placed, ass_path, audio, audio_start, duration, out, ffmpeg=ffmpeg, fade_in=fade_in
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(command, check=True)
    print(f"{len(planned_words)} mots, {len(placed)} plans, {duration:.2f} s")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Édit paroles 9:16 (un mot à la fois).")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--work")
    parser.add_argument("--ffmpeg", default=None)
    args = parser.parse_args(argv)

    ffmpeg = args.ffmpeg
    if not ffmpeg:
        import compat  # pont local : ffmpeg embarqué si absent du PATH

        ffmpeg = compat.resolve_tool("ffmpeg") or "ffmpeg"
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    out = render(spec, args.out, work=args.work, ffmpeg=ffmpeg)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

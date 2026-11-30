"""Short « hype » : coupes sur le beat, punch-in zoom, flash, texte qui claque.

Troisième format de short, à côté du montage scripté (`gta6_short.py`) et de
l'édit paroles (`lyric_edit.py`). Ici, **pas de voix off** : c'est la musique qui
donne le rythme. Chaque coupe tombe sur un temps, chaque plan reçoit un
punch-in (zoom rapide de 1,0 à 1,1 en 4 images) et un flash blanc de 50 ms, et
un texte court en capitales claque au centre.

    python scripts/hype_edit.py --spec hype.json --out short.mp4

Le fichier de spec :

    {
      "audio": "…\\\\full.webm",
      "audio_start": 61.94,
      "duration": 12.0,
      "bpm": 140.0,
      "beat_offset": 0.0,
      "cut_every": 2,
      "hook": "GTA 6 IS INSANE",
      "hook_to": 1.6,
      "credit": "GTA VI · Rockstar Games",
      "shots": [{"source": "…\\\\launch_4k.mp4", "start": 61.3,
                 "focus": 0.5, "bars": 0.05556}],
      "captions": [{"text": "THIS IS GTA 6", "start": 0.0}]
    }

- `bpm` / `beat_offset` : tempo et phase du morceau. `beat_offset` est le temps
  (dans le clip) du premier temps fort ; viser 0 en décalant `audio_start`.
- `cut_every` : 1 = une coupe par temps, 2 = une coupe tous les deux temps
  (rythme « fast edit » courant, et flash à 1,2 Hz au lieu de 2,3 Hz).
- `shots` : on coupe `length` secondes à partir de `start` (la durée vient du
  beat, pas de la spec). Si la liste est plus courte que le nombre de coupes,
  elle boucle.
- `captions` : un texte reste affiché jusqu'au suivant (comme les paroles).
- `hook` : carton jaune en haut, animé, au-dessus des textes.

`focus` et `bars` ont le même sens que dans `lyric_edit.py`.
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
VENDORED = ROOT / "integrations" / "gtavi" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(VENDORED) not in sys.path:
    sys.path.insert(0, str(VENDORED))

from gta6_style import esc, ts, wrap  # noqa: E402

W, H = 1080, 1920
FPS = 30

YELLOW = "&H0000E6FF"     # #FFE600
WHITE = "&H00FFFFFF"
BLACK = "&H00000000"

HOOK_Y = 760
CAPTION_Y = 1150
CREDIT_Y = 1812
HOOK_SIZE = 120
CAPTION_SIZE = 120
MAX_CHARS = 12            # caractères par ligne de texte plein cadre
MAX_LINES = 2
PUNCH = 1.10              # zoom atteint à la fin du punch
PUNCH_TIME = 0.12         # durée du punch (s)
FLASH = 0.05              # flash blanc sur la coupe (s)
MIN_CUT = 0.25            # une coupe plus courte est fusionnée


@dataclass
class Shot:
    source: str
    start: float
    focus: float = 0.5
    bars: float = 0.0


@dataclass
class PlacedShot:
    shot: Shot
    at: float
    length: float

    @property
    def until(self) -> float:
        return self.at + self.length


@dataclass
class Caption:
    text: str
    start: float
    end: float = 0.0

    @property
    def label(self) -> str:
        return self.text.strip().upper()


# --- Logique pure -----------------------------------------------------------

def beat_grid(bpm: float, duration: float, *, offset: float = 0.0, every: float = 1.0) -> list[float]:
    """Instants de coupe : 0, puis un temps sur `every` jusqu'à la durée.

    `offset` est la phase du premier temps fort. S'il tombe trop près du début
    (< 0,25 s), il est ignoré : on ne colle pas une coupe illisible.
    """
    if bpm <= 0:
        raise ValueError("bpm doit être positif")
    interval = 60.0 / float(bpm) * float(every)
    if interval <= 0:
        raise ValueError("intervalle de beat invalide")
    cuts = [0.0]
    moment = max(0.0, float(offset))
    if moment <= 1e-6:
        moment = interval
    while moment < duration - 1e-6:
        if moment >= MIN_CUT:
            cuts.append(round(moment, 4))
        moment += interval
    return cuts


def plan_cuts(shots: list[Shot], cuts: list[float], duration: float) -> list[PlacedShot]:
    """Pose les plans sur la grille : chaque coupe dure jusqu'à la suivante."""
    if not shots:
        raise ValueError("aucun plan à monter")
    if not cuts:
        cuts = [0.0]
    placed: list[PlacedShot] = []
    for index, at in enumerate(cuts):
        until = cuts[index + 1] if index + 1 < len(cuts) else duration
        length = until - at
        if length <= 0:
            continue
        placed.append(PlacedShot(shots[index % len(shots)], round(at, 4), round(length, 4)))
    if not placed:
        raise ValueError("aucun plan utilisable")
    return placed


def plan_captions(captions: list[Caption], duration: float) -> list[Caption]:
    """Ordonne et borne les textes : chacun dure jusqu'au suivant."""
    kept = [c for c in captions if c.label and 0.0 <= float(c.start) < duration]
    kept.sort(key=lambda c: float(c.start))
    planned: list[Caption] = []
    for index, caption in enumerate(kept):
        start = float(caption.start)
        following = float(kept[index + 1].start) if index + 1 < len(kept) else duration
        end = float(caption.end) if caption.end and float(caption.end) > start else following
        planned.append(Caption(caption.text, start, min(end, following, duration)))
    return planned


def _lines(text: str) -> str:
    lines = wrap(text, MAX_CHARS, max_lines=MAX_LINES)
    if not lines:
        return esc(text)
    return "\\N".join(esc(line) for line in lines)


def build_ass(
    captions: list[Caption],
    *,
    hook: str = "",
    hook_to: float = 0.0,
    credit: str = "",
    total: float = 0.0,
) -> str:
    """ASS : carton d'accroche, un texte par coupe, crédit discret."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Arial Black,{CAPTION_SIZE},{YELLOW},{YELLOW},{BLACK},{BLACK},-1,0,0,0,100,100,-1,0,1,10,0,5,40,40,0,1
Style: Hook,Arial Black,{HOOK_SIZE},{YELLOW},{YELLOW},{BLACK},{BLACK},-1,0,0,0,100,100,0,0,1,12,0,5,40,40,0,1
Style: Credit,Century Gothic,28,{WHITE},{WHITE},{BLACK},&H7F000000,0,0,0,0,100,100,4,0,1,0,0,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for caption in captions:
        # Le texte claque : il arrive à 112 % et retombe en 70 ms. Pas de fondu
        # d'entrée : la première image doit déjà porter le texte (vignette TikTok).
        events.append(
            f"Dialogue: 1,{ts(caption.start)},{ts(caption.end)},Caption,,0,0,0,,"
            f"{{\\pos({W // 2},{CAPTION_Y})\\fad(0,0)"
            f"\\fscx112\\fscy112\\t(0,70,\\fscx100\\fscy100)}}{_lines(caption.label)}"
        )
    if hook and hook_to > 0:
        events.append(
            f"Dialogue: 2,{ts(0)},{ts(min(hook_to, total or hook_to))},Hook,,0,0,0,,"
            f"{{\\pos({W // 2},{HOOK_Y})\\fad(0,120)"
            f"\\fscx92\\fscy92\\t(0,130,\\fscx104\\fscy104)\\t(130,210,\\fscx100\\fscy100)}}"
            f"{esc(hook.upper())}"
        )
    if credit and total > 0:
        events.append(
            f"Dialogue: 3,{ts(0)},{ts(total)},Credit,,0,0,0,,"
            f"{{\\pos({W // 2},{CREDIT_Y})\\alpha&H40&\\fad(400,300)}}{esc(credit)}"
        )
    return header + "\n".join(events) + "\n"


def _focus(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


def _bars(value: float) -> float:
    return min(0.45, max(0.0, float(value)))


def build_command(
    placed: list[PlacedShot],
    ass_path: str | Path,
    audio: str | Path,
    audio_start: float,
    duration: float,
    out_path: str | Path,
    *,
    ffmpeg: str = "ffmpeg",
    crf: int = 18,
    punch: float = PUNCH,
    flash: float = FLASH,
) -> list[str]:
    """N plans recadrés 9:16 + punch-in + flash, puis la musique, en une passe."""
    if not placed:
        raise ValueError("aucun plan à monter")
    sub = str(ass_path).replace("\\", "/").replace(":", "\\:")

    command = [ffmpeg, "-y", "-v", "error"]
    # Chaque coupe est quantifiée à l'image : sans cela, un `-t` de 1,0037 s
    # donne 30 ou 31 images et la grille de beats dérive de plusieurs images
    # sur 12 plans (les coupes ne tombent plus sur la musique).
    total_frames = max(1, int(round(duration * FPS)))
    bounds = [0]
    for shot in placed[1:]:
        bounds.append(int(round(shot.at * FPS)))
    bounds.append(total_frames)
    for index in range(1, len(bounds)):
        if bounds[index] <= bounds[index - 1]:
            bounds[index] = bounds[index - 1] + 1
    bounds[-1] = total_frames
    frame_counts = [bounds[index + 1] - bounds[index] for index in range(len(placed))]

    for shot, frames in zip(placed, frame_counts):
        # Marge de 0,2 s : `-t` doit fournir assez d'images, le trim coupe juste.
        command += [
            "-ss", f"{shot.shot.start:.3f}",
            "-t", f"{frames / FPS + 0.2:.3f}",
            "-i", shot.shot.source,
        ]
    audio_index = len(placed)
    command += ["-ss", f"{audio_start:.3f}", "-t", f"{duration:.3f}", "-i", str(audio)]

    punch = max(1.0, float(punch))
    rate = (punch - 1.0) / max(1e-3, PUNCH_TIME * FPS)
    graph: list[str] = []
    for index, (shot, frames) in enumerate(zip(placed, frame_counts)):
        focus = _focus(shot.shot.focus)
        bars = _bars(shot.shot.bars)
        band = (
            f"crop=iw:ih*(1-2*{bars:.5f}):0:ih*{bars:.5f},"
            if bars > 0
            else ""
        )
        # Pas de flash sur la première coupe : la première image du clip doit
        # rester l'image (c'est la vignette TikTok).
        blink = (
            f"fade=t=in:st=0:d={flash:.3f}:color=white,"
            if index > 0 and flash > 0
            else ""
        )
        graph.append(
            f"[{index}:v]{band}crop=ih*9/16:ih:(iw-ih*9/16)*{focus:.4f}:0,"
            f"scale={W}:{H}:flags=lanczos,setsar=1,"
            f"zoompan=z='min(1+{rate:.5f}*on,{punch:.3f})'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d=1:s={W}x{H}:fps={FPS},"
            f"trim=end_frame={frames},setpts=PTS-STARTPTS,"
            f"{blink}setsar=1[v{index}]"
        )
    video_inputs = "".join(f"[v{index}]" for index in range(len(placed)))
    graph.append(f"{video_inputs}concat=n={len(placed)}:v=1:a=0[vc]")
    fade_at = max(0.0, duration - 0.35)
    graph.append(
        f"[vc]eq=saturation=1.18:contrast=1.08:brightness=0.01,"
        f"colorbalance=rh=0.04:bh=-0.02,"
        f"vignette=PI/6,fade=t=out:st={fade_at:.3f}:d=0.35,"
        f"subtitles='{sub}'[vo]"
    )
    graph.append(
        f"[{audio_index}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"loudnorm=I=-14:TP=-1.5:LRA=11,"
        f"afade=t=out:st={max(0.0, duration - 0.4):.3f}:d=0.4[aout]"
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
    """Monte le short hype décrit par `spec`."""
    duration = float(spec["duration"])
    audio = str(spec["audio"])
    audio_start = float(spec.get("audio_start", 0.0))

    shots = [
        Shot(
            str(item["source"]),
            float(item["start"]),
            _focus(item.get("focus", 0.5)),
            _bars(item.get("bars", 0.0)),
        )
        for item in spec.get("shots") or []
    ]
    captions = [
        Caption(str(item.get("text", "")), float(item["start"]), float(item.get("end", 0.0)))
        for item in spec.get("captions") or []
    ]

    cuts = beat_grid(
        float(spec.get("bpm", 120.0)),
        duration,
        offset=float(spec.get("beat_offset", 0.0)),
        every=float(spec.get("cut_every", 1)),
    )
    placed = plan_cuts(shots, cuts, duration)
    planned_captions = plan_captions(captions, duration)

    out = Path(out)
    work = Path(work) if work else out.with_suffix("")
    work.mkdir(parents=True, exist_ok=True)

    ass_path = work / "hype.ass"
    ass_path.write_text(
        build_ass(
            planned_captions,
            hook=str(spec.get("hook", "")),
            hook_to=float(spec.get("hook_to", 0.0)),
            credit=str(spec.get("credit", "")),
            total=duration,
        ),
        encoding="utf-8",
    )
    command = build_command(
        placed,
        ass_path,
        audio,
        audio_start,
        duration,
        out,
        ffmpeg=ffmpeg,
        punch=float(spec.get("punch", PUNCH)),
        flash=float(spec.get("flash", FLASH)),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(command, check=True)
    print(f"{len(placed)} coupes, {len(planned_captions)} textes, {duration:.2f} s")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Short hype 9:16 (coupes sur le beat).")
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

"""Styles visuels des extraits (sous-titres, recadrage, zoom, hook).

Un style regroupe tout ce qui donne son identité visuelle à un clip :
la police et le rendu des sous-titres, le recadrage, un zoom éventuel et
la mise en page de l'accroche (« hook »).
"""

from __future__ import annotations

from dataclasses import dataclass, field


def _ass_color(rgba: str) -> str:
    """Convertit ``#RRGGBB[AA]`` (opacité FF = opaque) en couleur ASS ``&HAABBGGRR``.

    En ASS, l'alpha est inversé : ``00`` = opaque, ``FF`` = invisible.
    """
    value = rgba.lstrip("#")
    if len(value) == 6:
        r, g, b, a = value[0:2], value[2:4], value[4:6], "FF"
    elif len(value) == 8:
        r, g, b, a = value[0:2], value[2:4], value[4:6], value[6:8]
    else:
        r, g, b, a = "FF", "FF", "FF", "FF"
    alpha = f"{255 - int(a, 16):02X}"
    return f"&H{alpha}{b}{g}{r}".upper()


@dataclass(frozen=True)
class SubtitleStyle:
    """Rendu d'un bloc de texte (sous-titres ou accroche).

    Les tailles sont exprimées en pixels du script ASS (PlayResY = 1920) :
    48 ≈ sous-titre standard, 84 ≈ accroche TikTok.
    """

    font: str = "Arial"
    size: int = 48
    primary: str = "#FFFFFF"
    outline: str = "#000000"
    back: str = "#80000000"
    outline_width: int = 3
    shadow: int = 1
    bold: bool = False
    uppercase: bool = False
    alignment: int = 2          # 1 bas-gauche 2 bas-centre 5 milieu-centre 8 haut-centre
    margin_v: int = 90
    margin_h: int = 60
    border_style: int = 1       # 1 = contour, 3 = boîte opaque
    scale_x: int = 100
    scale_y: int = 100
    spacing: int = 0
    rtl: bool = False

    def to_ass_style(self, name: str) -> str:
        """Ligne ``Style:`` au format ASS."""
        bold = -1 if self.bold else 0
        return (
            f"Style: {name},{self.font},{self.size},{_ass_color(self.primary)},"
            f"{_ass_color(self.primary)},{_ass_color(self.outline)},{_ass_color(self.back)},"
            f"{bold},0,0,0,{self.scale_x},{self.scale_y},{self.spacing},0,"
            f"{self.border_style},{self.outline_width},{self.shadow},{self.alignment},"
            f"{self.margin_h},{self.margin_h},{self.margin_v},1"
        )


@dataclass(frozen=True)
class ClipStyle:
    """Identité visuelle complète d'un extrait."""

    name: str
    label: str
    description: str
    crop: str = "center"                 # center | top | fill
    zoom: float = 1.0                    # > 1 : zoom progressif (effet Ken Burns)
    background: str = "#000000"          # fond quand la source ne remplit pas le format
    subtitle: SubtitleStyle = field(default_factory=SubtitleStyle)
    hook_enabled: bool = True
    hook_duration: float = 3.0
    hook_style: SubtitleStyle = field(
        default_factory=lambda: SubtitleStyle(
            size=72,
            bold=True,
            border_style=3,
            alignment=8,
            margin_v=240,
            primary="#FFFFFF",
            back="#B3000000",
            outline_width=0,
            shadow=0,
        )
    )
    hook_uppercase: bool = True
    hook_max_chars: int = 52
    hook_animation: bool = False
    hook_box_color: str | None = None    # boîte pleine derrière un texte détouré (style référence)
    hook_emphasis: bool = False          # met en couleur le mot le plus fort de l'accroche
    hook_accent_color: str | None = None
    language_hint: str = ""
    # --- Montage / caméra ---------------------------------------------------
    camera_mode: str = "static"          # static | auto | dynamic | off | facecam
    tighten_silences: bool = False       # coupe les blancs trop longs (jump cuts)
    # --- Sous-titres dynamiques (TikTok modernes) -------------------------
    show_subtitles: bool = True
    caption_mode: str = "segment"        # segment | pop | karaoke
    words_per_cue: int = 3
    highlight_color: str = "#FFE600"
    pop_animation: bool = False
    # --- Étalonnage par style ---------------------------------------------
    contrast: float | None = None
    saturation: float | None = None
    vignette: bool = False
    # --- Face cam (visage du streamer superposé en bas) -------------------
    facecam_enabled: bool = False
    facecam_size: int = 320
    facecam_position: str = "bottom-center"   # bottom-center | bottom-left | bottom-right
    facecam_shape: str = "circle"             # circle | square
    facecam_margin: int = 140
    facecam_layout: str = "split"             # split | cam-bottom | blurred
    facecam_top_ratio: float = 0.67           # part de l'écran réservée au contenu
    facecam_region: float = 0.8               # élargissement de la zone caméra
    facecam_border: int = 0                   # liseré autour de la caméra en PiP (px)
    content_fit: str = "cover"                # cover | contain (évite de couper les bords)

    def is_rtl(self) -> bool:
        return self.subtitle.rtl or self.hook_style.rtl


def _style(name: str, label: str, description: str, **kwargs) -> ClipStyle:
    return ClipStyle(name=name, label=label, description=description, **kwargs)


# --- Catalogue ------------------------------------------------------------
STYLES: dict[str, ClipStyle] = {
    "default": _style(
        "default",
        "Par défaut",
        "Sous-titres blancs centrés en bas, pas de zoom.",
    ),
    "tiktok": _style(
        "tiktok",
        "TikTok",
        "Hook en gros en haut, zoom progressif, sous-titres karaoké dynamiques + face cam.",
        crop="center",
        zoom=1.08,
        subtitle=SubtitleStyle(
            font="Arial Black", size=62, bold=True, outline_width=7, shadow=2, margin_v=180,
        ),
        hook_enabled=True,
        hook_duration=3.0,
        hook_style=SubtitleStyle(
            font="Arial Black", size=88, bold=True, border_style=3, alignment=8, margin_v=280,
            primary="#FFFFFF", back="#CC000000", outline_width=0, shadow=0,
        ),
        hook_max_chars=42,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#FFE600",
        caption_mode="karaoke",
        words_per_cue=3,
        highlight_color="#FFE600",
        pop_animation=True,
        camera_mode="auto",
        tighten_silences=True,
        facecam_enabled=True,
        facecam_size=560,
        facecam_layout="cam-bottom",
        facecam_top_ratio=0.56,
        facecam_region=1.0,
        facecam_margin=40,
    ),
    "hormozi": _style(
        "hormozi",
        "Hormozi (Pop Jaune)",
        "Style viral 2-3 mots en capitales, mot actif jaune vif, contour épais et pop-in.",
        crop="center",
        zoom=1.08,
        subtitle=SubtitleStyle(
            font="Arial Black", size=76, bold=True, uppercase=True,
            primary="#FFFFFF", outline="#000000", back="#80000000",
            outline_width=8, shadow=3, alignment=2, margin_v=320,
        ),
        hook_enabled=True,
        hook_duration=2.8,
        hook_style=SubtitleStyle(
            font="Arial Black", size=84, bold=True, uppercase=True,
            border_style=3, alignment=8, margin_v=240,
            primary="#111111", back="#F2FFE600", outline_width=14, shadow=0,
        ),
        hook_max_chars=38,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#E11D48",
        caption_mode="karaoke",
        words_per_cue=2,
        highlight_color="#FFE600",
        pop_animation=True,
        camera_mode="auto",
        tighten_silences=True,
        contrast=1.08,
        saturation=1.12,
    ),
    "neon": _style(
        "neon",
        "Néon (Cyber / Phonk)",
        "Sous-titres karaoké rose électrique, ombre néon, contraste et vignettage ciné.",
        crop="center",
        zoom=1.08,
        subtitle=SubtitleStyle(
            font="Arial Black", size=70, bold=True, uppercase=True,
            primary="#FFFFFF", outline="#0B0B0F", back="#99FF2E88",
            outline_width=7, shadow=4, alignment=2, margin_v=280,
        ),
        hook_enabled=True,
        hook_duration=2.8,
        hook_style=SubtitleStyle(
            font="Arial Black", size=82, bold=True, uppercase=True,
            border_style=1, alignment=8, margin_v=240,
            primary="#FFFFFF", outline="#000000", back="#FF2E88",
            outline_width=9, shadow=5,
        ),
        hook_max_chars=40,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#FF2E88",
        caption_mode="karaoke",
        words_per_cue=3,
        highlight_color="#FF2E88",
        pop_animation=True,
        camera_mode="auto",
        contrast=1.10,
        saturation=1.18,
        vignette=True,
    ),
    "glass": _style(
        "glass",
        "Glass (Pilule TikTok)",
        "Boîte claire épurée façon TikTok natif, très lisible sur fond clair ou chargé.",
        crop="center",
        zoom=1.04,
        subtitle=SubtitleStyle(
            font="Arial", size=54, bold=True, uppercase=False,
            primary="#111111", outline="#EBFFFFFF", back="#EBFFFFFF",
            border_style=3, outline_width=16, shadow=0, alignment=2, margin_v=260,
        ),
        hook_enabled=True,
        hook_duration=3.0,
        hook_style=SubtitleStyle(
            font="Arial", size=70, bold=True, uppercase=False,
            border_style=3, alignment=8, margin_v=230,
            primary="#FFFFFF", back="#CC111111", outline_width=16, shadow=0,
        ),
        hook_uppercase=False,
        hook_max_chars=44,
        hook_animation=True,
        caption_mode="pop",
        words_per_cue=4,
        pop_animation=True,
    ),
    "story": _style(
        "story",
        "Story (Ciné)",
        "Narration élégante : texte crème, mot clé ambre, zoom doux et vignettage.",
        crop="center",
        zoom=1.04,
        subtitle=SubtitleStyle(
            font="Georgia", size=58, bold=True, uppercase=False,
            primary="#FFF8E7", outline="#14110F", back="#80000000",
            outline_width=5, shadow=2, alignment=2, margin_v=260,
        ),
        hook_enabled=True,
        hook_duration=3.2,
        hook_style=SubtitleStyle(
            font="Georgia", size=74, bold=True, uppercase=False,
            border_style=3, alignment=8, margin_v=240,
            primary="#FFF8E7", back="#CC14110F", outline_width=12, shadow=0,
        ),
        hook_uppercase=False,
        hook_max_chars=46,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#FFB703",
        caption_mode="karaoke",
        words_per_cue=4,
        highlight_color="#FFB703",
        pop_animation=False,
        contrast=1.07,
        saturation=1.05,
        vignette=True,
    ),
    "streamer_pro": _style(
        "streamer_pro",
        "Streamer Pro (Karaoké)",
        "Layout 56/44 avec caméra en bas et sous-titres karaoké cyan au-dessus du raccord.",
        zoom=1.0,
        subtitle=SubtitleStyle(
            font="Arial Black", size=58, bold=True, uppercase=True,
            primary="#FFFFFF", outline="#000000", back="#80000000",
            outline_width=6, shadow=2, margin_v=90,
        ),
        hook_enabled=True,
        hook_duration=3.0,
        hook_style=SubtitleStyle(
            font="Arial Black", size=76, bold=True,
            border_style=3, alignment=8, margin_v=210,
            primary="#FFFFFF", back="#D90B0B0F", outline_width=12, shadow=0,
        ),
        hook_max_chars=42,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#00F5D4",
        caption_mode="karaoke",
        words_per_cue=3,
        highlight_color="#00F5D4",
        pop_animation=True,
        camera_mode="auto",
        contrast=1.08,
        saturation=1.12,
        facecam_enabled=True,
        facecam_size=560,
        facecam_layout="cam-bottom",
        facecam_top_ratio=0.56,
        facecam_region=1.0,
        facecam_border=4,
    ),
    "split": _style(
        "split",
        "Split 2/3 + 1/3 (Référence)",
        "Layout de référence : contenu plein cadre sans doublon webcam sur 2/3 du haut, "
        "webcam plein cadre sur 1/3 du bas, accroche encadrée jaune, sans logo ni sous-titres.",
        zoom=1.0,
        subtitle=SubtitleStyle(
            font="Arial Black", size=58, bold=True, uppercase=True,
            primary="#FFFFFF", outline="#000000", back="#80000000",
            outline_width=6, shadow=2, margin_v=90,
        ),
        show_subtitles=False,
        hook_enabled=True,
        hook_duration=4.0,
        hook_style=SubtitleStyle(
            font="Arial Black", size=84, bold=True, uppercase=True,
            border_style=1, alignment=8, margin_v=240,
            primary="#FFFFFF", outline="#000000", back="#00000000",
            outline_width=6, shadow=2,
        ),
        hook_max_chars=36,
        hook_animation=False,
        hook_box_color="#F7DF1E",
        contrast=1.05,
        saturation=1.06,
        facecam_enabled=True,
        facecam_size=560,
        facecam_layout="cam-bottom",
        facecam_top_ratio=0.66,
        facecam_region=1.1,
        content_fit="cover",
    ),
    "hype": _style(
        "hype",
        "Hype",
        "Hook centré très visible, zoom rapide, sous-titres karaoké en capitales.",
        zoom=1.12,
        subtitle=SubtitleStyle(
            font="Arial Black", size=60, bold=True, uppercase=True, outline_width=7, shadow=2,
        ),
        hook_duration=2.5,
        hook_style=SubtitleStyle(
            font="Arial Black", size=96, bold=True, uppercase=True, border_style=3, alignment=5,
            primary="#FFE600", back="#CC000000", outline_width=0, shadow=0,
        ),
        hook_max_chars=40,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#FF2E88",
        caption_mode="karaoke",
        words_per_cue=2,
        highlight_color="#FF2E88",
        pop_animation=True,
        camera_mode="auto",
        tighten_silences=True,
        contrast=1.10,
        saturation=1.15,
    ),
    "podcast": _style(
        "podcast",
        "Podcast",
        "Sobre : pas de hook, sous-titres discrets, léger zoom.",
        zoom=1.03,
        hook_enabled=False,
        subtitle=SubtitleStyle(size=46, outline_width=4, margin_v=160),
    ),
    "clean": _style(
        "clean",
        "Clean",
        "Minimal : sous-titres fins, aucun effet, aucun hook.",
        zoom=1.0,
        hook_enabled=False,
        subtitle=SubtitleStyle(size=42, outline_width=3, margin_v=140),
    ),
    "reels": _style(
        "reels",
        "Reels / Shorts",
        "Hook en haut, sous-titres dynamiques compacts, format vertical.",
        zoom=1.05,
        subtitle=SubtitleStyle(font="Arial Black", size=56, bold=True, outline_width=6, margin_v=190),
        hook_duration=2.8,
        hook_style=SubtitleStyle(
            font="Arial Black", size=82, bold=True, border_style=3, alignment=8, margin_v=260,
            primary="#FFFFFF", back="#B3000000", outline_width=0, shadow=0,
        ),
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#FFE600",
        caption_mode="pop",
        words_per_cue=4,
        pop_animation=True,
        camera_mode="auto",
        tighten_silences=True,
    ),
    "streamer": _style(
        "streamer",
        "Streamer (caméra plein cadre)",
        "Layout de référence : contenu sur 56 % du haut, caméra du streamer "
        "en plein cadre sur 44 % du bas, sans cercle.",
        zoom=1.0,
        subtitle=SubtitleStyle(size=46, bold=True, outline_width=5, margin_v=90),
        hook_enabled=True,
        hook_duration=3.0,
        hook_style=SubtitleStyle(
            size=72, bold=True, border_style=3, alignment=8, margin_v=220,
            primary="#FFFFFF", back="#CC000000", outline_width=0, shadow=0,
        ),
        hook_max_chars=44,
        hook_emphasis=True,
        hook_accent_color="#FFE600",
        camera_mode="auto",
        facecam_enabled=True,
        facecam_size=560,
        facecam_layout="cam-bottom",
        facecam_top_ratio=0.56,
        facecam_region=1.0,
    ),
    "gaming": _style(
        "gaming",
        "Gaming (Caméra dynamique)",
        "Face cam en bandeau, changements de caméra calés sur les phrases, punch-ins, "
        "silences resserrés et karaoké vert néon.",
        crop="center",
        zoom=1.09,
        subtitle=SubtitleStyle(
            font="Arial Black", size=62, bold=True, uppercase=True,
            primary="#FFFFFF", outline="#000000", back="#80000000",
            outline_width=7, shadow=3, alignment=2, margin_v=320,
        ),
        hook_enabled=True,
        hook_duration=3.0,
        hook_style=SubtitleStyle(
            font="Arial Black", size=88, bold=True, uppercase=True,
            border_style=3, alignment=8, margin_v=250,
            primary="#FFFFFF", back="#E6111116", outline_width=0, shadow=0,
        ),
        hook_max_chars=42,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#7CFF00",
        caption_mode="karaoke",
        words_per_cue=2,
        highlight_color="#7CFF00",
        pop_animation=True,
        camera_mode="auto",
        tighten_silences=True,
        contrast=1.10,
        saturation=1.16,
        vignette=True,
        facecam_enabled=True,
        facecam_size=560,
        facecam_layout="cam-bottom",
        facecam_top_ratio=0.58,
        facecam_region=1.05,
        facecam_border=5,
        facecam_margin=120,
    ),
    "punch": _style(
        "punch",
        "Punch-in (sans caméra)",
        "Montage serré sans face cam : punch-ins sur les phrases, silences coupés, "
        "karaoké rouge et hook accentué.",
        crop="center",
        zoom=1.06,
        subtitle=SubtitleStyle(
            font="Arial Black", size=64, bold=True, uppercase=True,
            primary="#FFFFFF", outline="#000000", back="#80000000",
            outline_width=7, shadow=3, alignment=2, margin_v=280,
        ),
        hook_enabled=True,
        hook_duration=2.8,
        hook_style=SubtitleStyle(
            font="Arial Black", size=94, bold=True, uppercase=True,
            border_style=3, alignment=8, margin_v=260,
            primary="#FFFFFF", back="#DD111111", outline_width=0, shadow=0,
        ),
        hook_max_chars=40,
        hook_animation=True,
        hook_emphasis=True,
        hook_accent_color="#FF3B30",
        caption_mode="karaoke",
        words_per_cue=3,
        highlight_color="#FF3B30",
        pop_animation=True,
        camera_mode="auto",
        tighten_silences=True,
        contrast=1.09,
        saturation=1.14,
        vignette=True,
    ),
    "arabic": _style(
        "arabic",
        "عربي (RTL)",
        "Hook et sous-titres alignés pour l'arabe : police à couverture arabe, "
        "texte centré, interligne plus généreux.",
        subtitle=SubtitleStyle(
            font="Arial", size=54, bold=True, outline_width=5, margin_v=170,
            alignment=2, rtl=True,
        ),
        hook_enabled=True,
        hook_duration=3.0,
        hook_style=SubtitleStyle(
            font="Arial", size=84, bold=True, border_style=3, alignment=8, margin_v=280,
            primary="#FFFFFF", back="#CC000000", outline_width=0, shadow=0, rtl=True,
        ),
        hook_max_chars=48,
        language_hint="ar",
    ),
}

DEFAULT_STYLE = "default"


def get_style(name: str | None) -> ClipStyle:
    """Renvoie un style par son nom (repli sur le style par défaut)."""
    if not name:
        return STYLES[DEFAULT_STYLE]
    return STYLES.get(name.strip().lower(), STYLES[DEFAULT_STYLE])


def style_names() -> list[str]:
    return list(STYLES)


def style_for_language(language: str | None, preferred: str | None = None) -> ClipStyle:
    """Choisit le style : celui demandé, sinon celui adapté à la langue."""
    if preferred:
        return get_style(preferred)
    code = (language or "").lower().split("-")[0]
    if code in {"ar", "fa", "he", "ur"}:
        return STYLES["arabic"]
    return STYLES[DEFAULT_STYLE]

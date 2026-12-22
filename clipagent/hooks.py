"""Accroche « hook » : la phrase qui fait rester l'utilisateur dans les 2-3
premières secondes d'un clip (format TikTok / Reels / Shorts).

Deux sources possibles :
1. le hook rédigé par l'agent LLM (via l'outil `propose_clip`) ;
2. à défaut, la meilleure phrase d'ouverture de l'extrait, nettoyée, raccourcie
   et classée selon son potentiel d'accroche (question, chiffre, mot fort).
"""

from __future__ import annotations

import re
from typing import Sequence

from .models import Clip, Segment

_SENTENCE_RE = re.compile(r"(?<=[.!?…؟।])\s+")
# Lettres (toutes langues), chiffres, apostrophes et tirets : conserve « L'IA »
# et les mots arabes au lieu de les couper à l'apostrophe.
_TOKEN_RE = re.compile(r"[\w'’\-]+", re.UNICODE)
_WORD_RE = re.compile(r"[\w؀-ۿऀ-ॿ]+", re.UNICODE)

# Mots inutiles en ouverture d'un short.
_FILLERS = re.compile(
    r"^(?:bonjour|salut|bonsoir|eh bien|du coup|alors|voil[àa]|bienvenue|hey|hello)\b[\s,]*",
    re.IGNORECASE,
)
_FILLERS_2 = re.compile(
    r"^(?:[àa] tous|[àa] toutes|[àa] vous|tout le monde|everyone|a todos|مرحبا بكم)\b[\s,]*",
    re.IGNORECASE,
)

# Mots qui portent une accroche (français, anglais, arabe).
_STRONG_WORDS = re.compile(
    r"\b(?:secret|cl[ée]|erreur|v[ée]rit[ée]|pourquoi|comment|jamais|personne|"
    r"incroyable|inattendu|attention|gratuit|gratuitement|record|explose|doubl[ée]|"
    r"insane|crazy|never|nobody|hidden|mistake|truth|why|how|free|stop|warning|"
    r"best|worst|money|million|billion|سر|خطأ|لماذا|كيف|مجانا|مجاناً|مستحيل)\b",
    re.IGNORECASE,
)
_STOPWORDS = {
    "le", "la", "les", "un", "une", "des", "de", "du", "et", "ou", "à", "a",
    "au", "aux", "en", "on", "il", "elle", "ils", "elles", "ce", "cet", "cette",
    "ces", "que", "qui", "quoi", "dont", "où", "est", "sont", "était", "été",
    "être", "avoir", "ai", "as", "avons", "avez", "ont", "je", "tu", "nous",
    "vous", "se", "sa", "son", "ses", "mon", "ma", "mes", "ton", "ta", "tes",
    "pour", "par", "sur", "dans", "avec", "sans", "mais", "donc", "car", "ne",
    "pas", "plus", "moins", "très", "trop", "bien", "tout", "tous", "toute",
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with",
    "is", "are", "was", "were", "be", "been", "it", "this", "that", "these",
    "those", "i", "you", "he", "she", "we", "they", "his", "her", "their",
    "my", "your", "our", "not", "no", "so", "but", "at", "by", "from", "as",
    "في", "من", "على", "إلى", "الى", "عن", "أن", "ان", "هذا", "هذه", "ذلك",
    "التي", "الذي", "مع", "كان", "هو", "هي", "ما", "لا", "لم",
}


def is_rtl_language(language: str | None) -> bool:
    """Vrai pour les langues écrites de droite à gauche."""
    code = (language or "").lower().split("-")[0]
    return code in {"ar", "fa", "he", "ur", "ps", "sd", "yi"}


def clean_hook(text: str, *, max_chars: int = 52, uppercase: bool = True) -> str:
    """Nettoie une accroche : une phrase, sans mots de remplissage, bornée."""
    if not text:
        return ""
    cleaned = " ".join(str(text).split())
    cleaned = _FILLERS.sub("", cleaned).strip()
    cleaned = _FILLERS_2.sub("", cleaned).strip()
    sentences = [s.strip() for s in _SENTENCE_RE.split(cleaned) if s.strip()]
    if sentences:
        cleaned = sentences[0]
    cleaned = cleaned.strip(" .,-–—")
    if len(cleaned) > max_chars:
        cut = cleaned[: max_chars - 1]
        space = cut.rfind(" ")
        if space > max_chars * 0.6:
            cut = cut[:space]
        cleaned = cut.rstrip() + "…"
    if uppercase and not _is_rtl(cleaned):
        cleaned = cleaned.upper()
    return cleaned


def _is_rtl(text: str) -> bool:
    """Détecte la présence de caractères arabes (pas de mise en capitales)."""
    return bool(re.search(r"[؀-ۿ]", text))


def _hook_quality(text: str) -> float:
    """Score heuristique d'une phrase d'ouverture (0..~1)."""
    text = str(text).strip()
    if not text:
        return 0.0
    score = 0.0
    if "?" in text or "؟" in text:
        score += 0.35
    if re.search(r"\d", text):
        score += 0.25
    if _STRONG_WORDS.search(text):
        score += 0.40
    words = _TOKEN_RE.findall(text)
    if 3 <= len(words) <= 9:
        score += 0.15
    elif len(words) > 14:
        score -= 0.15
    # Une phrase trop longue devient illisible en gros caractères.
    if len(text) > 90:
        score -= 0.10
    return score


def hook_from_transcript(
    segments: list[Segment],
    start: float,
    end: float,
    *,
    max_chars: int = 52,
    uppercase: bool = True,
) -> str:
    """Construit une accroche à partir du début de l'extrait (sans LLM).

    On regarde les premières phrases de l'extrait et on garde celle qui a le
    meilleur potentiel (question, chiffre, mot fort), de préférence tôt.
    """
    texts = [s.text for s in segments if s.end > start and s.start < end]
    if not texts:
        return ""
    opening = " ".join(texts).strip()
    raw_sentences = [s.strip() for s in _SENTENCE_RE.split(opening) if s.strip()]
    if not raw_sentences:
        return ""
    candidates: list[tuple[str, float]] = []
    for index, sentence in enumerate(raw_sentences[:5]):
        # 9 mots maximum : l'accroche doit rester lisible en 3 secondes.
        tokens = _TOKEN_RE.findall(sentence)
        payload = " ".join(tokens[:9])
        # Garde le point d'interrogation / d'exclamation quand la phrase n'est
        # pas tronquée : « POURQUOI PERSONNE N'EN PARLE ? » claque davantage.
        ending = sentence.rstrip()[-1:] if sentence.rstrip() else ""
        if ending in {"?", "!", "…", "؟"} and len(tokens) <= 9:
            payload += ending
        cleaned = clean_hook(payload, max_chars=max_chars, uppercase=uppercase)
        if not cleaned:
            continue
        # Léger bonus aux phrases d'ouverture (continuité avec la voix).
        score = _hook_quality(sentence) - index * 0.04
        candidates.append((cleaned, score))
    if not candidates:
        return ""
    return max(candidates, key=lambda item: item[1])[0]


def hook_lines(text: str, *, max_lines: int = 2, max_chars_per_line: int = 26) -> list[str]:
    """Découpe une accroche en 2 lignes maximum (lecture verticale).

    Aucun mot n'est perdu : au-delà de ``max_lines - 1``, les mots restants
    rejoignent la dernière ligne.
    """
    words = str(text).split()
    if not words:
        return []
    if len(" ".join(words)) <= max_chars_per_line:
        return [" ".join(words)]

    lines: list[str] = []
    current = ""
    for index, word in enumerate(words):
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > max_chars_per_line:
            if len(lines) == max_lines - 1:
                # dernière ligne : on accepte le reste des mots
                lines.append(" ".join(words[index - len(current.split()) :]))
                current = ""
                break
            lines.append(current)
            current = word
        else:
            current = candidate
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines[:max_lines]


def _word_weight(word: str) -> float:
    """Poids d'emphase d'un mot (chiffre > mot fort > longueur)."""
    cleaned = word.strip(".,;:!?…\"'()[]{}«»").lower()
    if not cleaned:
        return -10.0
    weight = len(cleaned) * 0.08
    if any(ch.isdigit() for ch in cleaned):
        weight += 3.0
    if _STRONG_WORDS.search(cleaned):
        weight += 4.0
    if cleaned in _STOPWORDS:
        weight -= 3.0
    if word.isupper() and len(word) > 2:
        weight += 0.35
    return weight


def strongest_word_index(lines: Sequence[str]) -> tuple[int, int] | None:
    """Position ``(ligne, mot)`` du mot le plus fort d'une accroche.

    Retourne ``None`` si aucune ligne ne contient de mot. À égalité, le mot le
    plus tardif gagne : mettre l'accent sur la fin du hook est plus percutant.
    """
    best: tuple[int, int] | None = None
    best_score = float("-inf")
    for line_index, line in enumerate(lines):
        for word_index, word in enumerate(str(line).split()):
            score = _word_weight(word)
            if score >= best_score:
                best_score = score
                best = (line_index, word_index)
    return best


def resolve_hook(clip: Clip, segments: list[Segment], *, max_chars: int = 52, uppercase: bool = True) -> str:
    """Hook de l'extrait : celui de l'agent s'il existe, sinon déduit du transcript."""
    if clip.hook:
        return clean_hook(clip.hook, max_chars=max_chars, uppercase=uppercase)
    return hook_from_transcript(
        segments,
        clip.start,
        clip.end,
        max_chars=max_chars,
        uppercase=uppercase,
    )

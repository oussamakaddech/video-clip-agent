"""Agent IA (OpenAI Agents SDK) chargé de sélectionner les extraits.

Le LLM ne fait que *proposer* : la validation (bornes, durées, doublons) est
assurée par ``clipagent.selection``, qui reste une logique pure et testable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .config import Settings
from .models import Clip, ClipProposal, Segment
from .refinement import ClipRefinement
from .transcript import Transcript

AGENT_INSTRUCTIONS = """
Tu es un monteur vidéo spécialisé dans le « clipping » de contenu long
(podcasts, webinaires, conférences, cours) en extraits courts et verticals.

OBJECTIF
Sélectionner les extraits les plus « partageables » : autonomes, compréhensibles
hors contexte, accrocheurs dès la première seconde.

MÉTHODE
1. Commence par lire la transcription de TA portion (outil `read_transcript`,
   limité à la plage indiquée dans la demande) : d'abord un survol (tête), puis
   les zones qui t'intéressent. Tu ne vois pas le reste de la vidéo.
2. Repère les moments forts : annonces de résultats, chiffres marquants,
   counterintuitive, demonstrations pratiques, questions rhétoriques, phrases
   à forte charge émotionnelle, résolutions de problème.
3. Pour chaque candidat, appelle `propose_clip` avec :
   - start / end : bornes en secondes, issues de la transcription ;
   - title : accroche courte (< 70 caractères) ;
   - reason : pourquoi c'est un bon extrait (une phrase) ;
   - score : confiance entre 0 et 1 ;
   - tags : 0 à 4 mots-clés.
4. Appelle `finish_selection` une fois tes propositions enregistrées.

CONTRAINTES
- Respecte strictement min_clip et max_clip secondes indiqués dans la demande.
- Un extrait doit commencer sur un début de phrase et finir sur une fin de
  phrase : jamais au milieu d'une phrase.
- Deux extraits ne doivent pas se recouvrir fortement : privilégie des zones
  distinctes de la vidéo.
- Ne propose jamais d'extrait hors de la durée de la vidéo.
- Vise des extraits qui fonctionnent coupés verticalement (9:16) : évite les
  moments nécessitant de lire un tableau ou un texte large à l'écran.

Si la transcription est pauvre, propose malgré tout les meilleurs segments
disponibles plutôt que de ne rien retourner.
""".strip()


LIVESTREAM_GUIDANCE = """
CONTEXTE LIVESTREAM (VOD longue)
- Une VOD de plusieurs heures contient des phases très différentes : lancement,
  discussion, jeu, réaction au chat, annonce, démonstration, débat, fin de stream.
- Cherche les pics : reaction vive du streamer, moment drôle, annonce importante,
  chiffre marquant, émotion forte, réponse à une question du chat, palmares.
- Ignore les phases vides : attente, discussion administrative, générique de fin,
  pauses longues sans contenu.
- Chaque extrait doit rester compréhensible sans avoir vu le reste du live :
  commence par une phrase qui pose le sujet.
- Ne propose jamais deux extraits qui parlent de la même chose.
""".strip()


HOOK_GUIDANCE = """
HOOK (accroche des 3 premières secondes — format TikTok / Reels / Shorts)
Pour chaque extrait, renseigne `hook` : une accroche courte
- 4 à 9 mots, 45 caractères maximum ;
- qui crée une curiosité immédiate : question, chiffre, promesse, contradiction ou avertissement ;
- qui commence par le mot le plus fort ou le plus surprenant (jamais par « Bonjour » ou « Alors ») ;
- qui se termine par le mot clé à retenir : c'est lui qui sera mis en couleur à l'écran ;
- compréhensible seule, sans le contexte de la vidéo, et fidèle au début de l'extrait ;
- dans la langue du contenu de la vidéo ;
- pas de ponctuation finale, pas d'introduction, pas de nom de l'auteur, pas de question creuse
  (« Tu savais que ? »), pas de clickbait sans rapport avec la parole.

Exemples (français) : « Et si l'IA faisait tout le montage ? », « On a doublé l'engagement en un mois ».
Exemples (arabe) : « هل يمكن للذكاء الاصطناعي أن يقص الفيديو؟ », « ضاعفنا التفاعل في شهر واحد ».
""".strip()


ARABIC_GUIDANCE = """
LANGUE : le contenu est en ARABE.
- Rédige `title`, `reason` et `hook` en arabe.
- Respecte la ponctuation arabe (، ؟) et n'utilise pas de latin pour les mots arabes.
- Les timestamps restent en secondes ; le hook doit être en arabe, lisible de droite à gauche.
""".strip()


REFINE_INSTRUCTIONS = """
Tu es un monteur vidéo senior spécialisé dans les Shorts viraux (TikTok,
Reels, YouTube Shorts). On te confie des extraits DÉJÀ sélectionnés dans une
vidéo longue : ta mission est de PRÉCISER leur moment fort et leur accroche.

MÉTHODE
1. Pour chaque extrait, lis la transcription autour de l'extrait (elle est
   fournie dans la demande ; utilise `read_transcript(start, end)` pour lire
   une autre plage de la vidéo si le contexte manque).
2. Précise le MOMENT FORT :
   - décale `start` sur le début de la phrase qui accroche vraiment (question,
     chiffre, annonce, réaction) et `end` sur la fin de la phrase qui conclut
     ou lâche la chute ; ne coupe jamais au milieu d'une phrase ;
   - reste sur le même sujet : l'extrait affiné doit garder l'essentiel du
     moment d'origine (un décalage de quelques secondes, pas un autre extrait) ;
   - respecte strictement min_clip et max_clip secondes ;
   - indique `peak` : l'instant le plus fort ou le plus spectaculaire (secondes
     absolues) à l'intérieur des bornes finales.
3. Précise le HOOK : réécris-le s'il est faible, générique, trop long ou mal
   aligné sur le début de l'extrait. Il doit être fidèle à la parole, court
   et percutant.
4. Ajuste `title` (court), `reason` (une phrase : pourquoi ce moment est fort)
   et `score` (confiance de 0 à 1).

OUTILS
- `refine_clip(index, start, end, hook, title, reason, score, peak)` :
  enregistre l'affinage d'un extrait (index = numéro fourni dans la demande).
- `read_transcript(start, end)` : relit la transcription entre deux bornes.
- `finish_refinement()` : signale la fin de l'affinage.

CONTRAINTES
- Appelle `refine_clip` pour chaque extrait fourni (au moins une fois par index).
- Toutes les bornes et `peak` sont en secondes ABSOLUES de la vidéo.
- N'invente rien : le hook et le pic doivent être fidèles à la transcription.
- Rédige `hook`, `title` et `reason` dans la langue du contenu.
""".strip()


def refine_instructions_for(settings: Settings) -> str:
    """Instructions de l'agent d'affinage (langue, hook, style)."""
    from .styles import get_style

    style = get_style(settings.style)
    parts = [REFINE_INSTRUCTIONS]
    if settings.hook_enabled:
        parts.append(HOOK_GUIDANCE)
        parts.append(
            f"Le style « {style.name} » affiche le hook sur {style.hook_max_chars} "
            "caractères maximum : reste sous cette limite."
        )
    code = (settings.language or "").lower().split("-")[0]
    if code in {"ar", "fa", "he", "ur"}:
        parts.append(ARABIC_GUIDANCE)
    return "\n\n".join(parts)


def instructions_for(settings: Settings) -> str:
    """Construit les instructions de l'agent selon la langue et le profil."""
    parts = [AGENT_INSTRUCTIONS]
    if settings.profile == "livestream":
        parts.append(LIVESTREAM_GUIDANCE)
    if settings.hook_enabled:
        parts.append(HOOK_GUIDANCE)
    code = (settings.language or "").lower().split("-")[0]
    if code in {"ar", "fa", "he", "ur"}:
        parts.append(ARABIC_GUIDANCE)
    return "\n\n".join(parts)


@dataclass
class AgentContext:
    """Mémoire partagée entre l'agent et ses outils."""

    transcript: Transcript
    duration: float = 0.0
    min_clip: float = 20.0
    max_clip: float = 90.0
    max_clips: int = 5
    chunk_start: float = 0.0
    chunk_end: float = 0.0
    proposals: list[ClipProposal] = field(default_factory=list)
    finished: bool = False
    notes: list[str] = field(default_factory=list)

    def add(self, proposal: ClipProposal) -> int:
        self.proposals.append(proposal)
        return len(self.proposals)


def _read_transcript_window(
    transcript: Transcript, duration: float, start: float, end: float
) -> str:
    """Texte horodaté d'une plage, avec indication du contenu voisin si vide."""
    if end <= start:
        return "Intervalle invalide : end doit être > start."
    if duration and end > duration:
        end = duration
    window = transcript.window(start, end)
    if window:
        return transcript.window_text(start, end)
    # Plage vide : on indique le prochain contenu disponible pour éviter
    # que l'agent boucle sur des trous.
    following = [s for s in transcript.segments if s.start >= end]
    if following:
        nxt = following[0]
        return (
            f"Aucun contenu entre {start:.0f} s et {end:.0f} s. "
            f"Le contenu suivant commence à {nxt.start:.0f} s."
        )
    previous = [s for s in transcript.segments if s.end <= start]
    if previous:
        prev = previous[-1]
        return (
            f"Aucun contenu entre {start:.0f} s et {end:.0f} s. "
            f"Le dernier contenu disponible se termine à {prev.end:.0f} s."
        )
    return f"Aucun contenu entre {start:.0f} s et {end:.0f} s."


def _build_tools(context: AgentContext, *, strict: bool = True):
    """Crée les outils exposés à l'agent (import différé pour ne pas dépendre du SDK)."""
    from agents import function_tool

    @function_tool(strict_mode=strict)
    def read_transcript(start: float, end: float) -> str:
        """Lit la transcription entre deux bornes (secondes) et la retourne horodatée."""
        return _read_transcript_window(context.transcript, context.duration, start, end)

    @function_tool(strict_mode=strict)
    def read_transcript_head(limit: int = 40) -> str:
        """Lit les N premiers segments de la transcription (vue d'ensemble)."""
        limit = max(1, min(int(limit), 400))
        segments = context.transcript.segments[:limit]
        return "\n".join(
            f"[{s.start:.2f} - {s.end:.2f}] {s.text}" for s in segments
        )

    @function_tool(strict_mode=strict)
    def propose_clip(
        start: float,
        end: float,
        title: str,
        reason: str = "",
        score: float = 0.5,
        tags: list[str] | None = None,
        hook: str = "",
    ) -> str:
        """Enregistre une proposition d'extrait (bornes en secondes)."""
        if len(context.proposals) >= context.max_clips:
            return (
                f"Limite atteinte ({context.max_clips} propositions). "
                "Appelle `finish_selection`."
            )
        proposal = ClipProposal(
            start=float(start),
            end=float(end),
            title=str(title),
            reason=str(reason),
            score=float(score),
            tags=[str(t) for t in (tags or [])],
            hook=str(hook),
        )
        count = context.add(proposal)
        return f"Proposition #{count} enregistrée : {proposal.start:.1f}s → {proposal.end:.1f}s « {proposal.title} »."

    @function_tool(strict_mode=strict)
    def finish_selection() -> str:
        """Signale la fin de la sélection des extraits."""
        context.finished = True
        return f"Sélection terminée : {len(context.proposals)} proposition(s)."

    return [read_transcript, read_transcript_head, propose_clip, finish_selection]


def resolve_model(settings: Settings):
    """Retourne le modèle à utiliser.

    - endpoint OpenAI standard → modèle par défaut du SDK (API Responses) ;
    - endpoint compatible OpenAI tiers (NVIDIA, Together, vLLM…) → client
      Chat Completions dédié, car l'API ``/responses`` n'y existe pas.
    """
    if not settings.base_url and not settings.chat_completions:
        return settings.model

    from openai import AsyncOpenAI

    from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel

    client = AsyncOpenAI(
        api_key=settings.api_key or "EMPTY",
        base_url=settings.base_url or None,
    )
    return OpenAIChatCompletionsModel(model=settings.model, openai_client=client)


def build_agent(settings: Settings, context: AgentContext):
    """Construit l'agent OpenAI Agents SDK."""
    from agents import Agent, ModelSettings

    return Agent(
        name="Highlight Analyst",
        instructions=instructions_for(settings),
        model=resolve_model(settings),
        tools=_build_tools(context, strict=settings.strict_tools),
        model_settings=ModelSettings(
            temperature=0.2,
            tool_choice="auto",
        ),
    )


def build_user_request(settings: Settings, context: AgentContext, extra_instruction: str = "") -> str:
    """Message utilisateur décrivant la mission courante."""
    duration = context.duration or context.transcript.duration
    request = (
        "Analyse la transcription ci-dessous et sélectionne les meilleurs extraits.\n\n"
        f"- Durée de la vidéo : {duration:.1f} s\n"
        f"- Plage couverte par CETTE portion de transcription : "
        f"{context.chunk_start:.1f} s → {context.chunk_end:.1f} s\n"
        f"- Nombre d'extraits souhaité : {context.max_clips}\n"
        f"- Durée d'un extrait : entre {context.min_clip:.0f} s et {context.max_clip:.0f} s\n"
        f"- Langue de rédaction de `title`, `reason` et `hook` : "
        f"{settings.language or 'la langue de la transcription'} (si la transcription "
        "est en anglais, écris en anglais ; si elle est en arabe, écris en arabe)\n"
        f"- Format cible : {settings.aspect_ratio} ({settings.width}x{settings.height})\n\n"
        "TRANSCRIPTION (début) :\n"
        f"{context.transcript.to_markdown(max_chars=12000)}\n"
    )
    if extra_instruction:
        request += f"\nConsignes complémentaires de l'utilisateur :\n{extra_instruction}\n"
    request += (
        "\nRappel : utilise `read_transcript` pour explorer la suite, `propose_clip` pour "
        "chaque extrait, puis `finish_selection`."
    )
    return request


def _run_agent_sync(agent, request: str, *, max_turns: int, run_config):
    """Exécute l'agent hors de toute boucle d'événements active.

    Playwright (mode synchrone) fait tourner une boucle asyncio dans le thread
    courant : ``Runner.run_sync`` y refuse de s'exécuter. On déporte donc
    l'appel dans un thread de travail, où aucune boucle n'est active.
    """
    import asyncio
    import threading

    from agents import Runner

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return Runner.run_sync(agent, request, max_turns=max_turns, run_config=run_config)

    outcome: dict[str, object] = {}

    def worker() -> None:
        try:
            outcome["value"] = Runner.run_sync(
                agent, request, max_turns=max_turns, run_config=run_config
            )
        except BaseException as exc:  # noqa: BLE001
            outcome["error"] = exc

    thread = threading.Thread(target=worker, name="clipagent-agent")
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]  # type: ignore[misc]
    return outcome.get("value")


def _export_credentials(settings: Settings) -> None:
    """Exporte la clé et l'endpoint *explicites* (CLI/Settings) vers l'environnement.

    Les valeurs passées en argument priment sur une variable déjà présente dans
    l'environnement : on utilise ``os.environ[...] =`` et non ``setdefault``.
    """
    import os

    if settings.api_key:
        os.environ["OPENAI_API_KEY"] = settings.api_key
    if settings.base_url:
        os.environ["OPENAI_BASE_URL"] = settings.base_url
    if not settings.tracing:
        # Le tracing du SDK appelle l'API OpenAI : inutile (et 401) avec un endpoint tiers.
        os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "1"


def run_agent(
    transcript: Transcript,
    settings: Settings,
    *,
    duration: float | None = None,
    extra_instruction: str = "",
    max_turns: int = 40,
) -> tuple[list[ClipProposal], AgentContext]:
    """Exécute l'agent et renvoie les propositions brutes + le contexte."""
    from agents import RunConfig

    _export_credentials(settings)

    context = AgentContext(
        transcript=transcript,
        duration=duration or transcript.duration,
        min_clip=settings.min_clip_seconds,
        max_clip=settings.max_clip_seconds,
        max_clips=settings.num_clips,
    )
    agent = build_agent(settings, context)
    request = build_user_request(settings, context, extra_instruction)
    run_config = RunConfig(tracing_disabled=not settings.tracing)
    _run_agent_sync(agent, request, max_turns=max_turns, run_config=run_config)
    return context.proposals, context


def split_transcript(
    transcript: Transcript,
    *,
    chunk_chars: int = 12_000,
    overlap_chars: int = 800,
) -> list[list[Segment]]:
    """Découpe la transcription en portions analysables par l'agent.

    Une VOD de plusieurs heures ne tient pas dans un seul prompt : on analyse
    donc la transcription portion par portion, avec un léger recouvrement pour
    ne pas couper un extrait au milieu d'une phrase.
    """
    if not transcript.segments:
        return []

    chunks: list[list[Segment]] = []
    current: list[Segment] = []
    size = 0

    for segment in transcript.segments:
        current.append(segment)
        size += len(segment.text)

        if size >= chunk_chars:
            chunks.append(current)
            # recouvrement : les derniers segments sont rejoués au début de la portion suivante
            overlap = current[-2:] if len(current) >= 2 else current[-1:]
            current = list(overlap)
            size = sum(len(s.text) for s in overlap)

    if current:
        chunks.append(current)
    return chunks


def run_agent_chunked(
    transcript: Transcript,
    settings: Settings,
    *,
    duration: float | None = None,
    extra_instruction: str = "",
    max_chunks: int | None = None,
    max_turns: int = 40,
) -> tuple[list[ClipProposal], int]:
    """Analyse la transcription portion par portion et fusionne les propositions.

    Retourne les propositions et le nombre de portions analysées.
    """
    chunks = split_transcript(transcript, chunk_chars=settings.chunk_chars)
    if max_chunks:
        chunks = chunks[:max_chunks]
    if not chunks:
        return [], 0

    from agents import RunConfig

    _export_credentials(settings)
    run_config = RunConfig(tracing_disabled=not settings.tracing)

    all_proposals: list[ClipProposal] = []
    failures: list[Exception] = []
    for chunk in chunks:
        sub = Transcript(segments=chunk, source=transcript.source)
        context = AgentContext(
            transcript=sub,
            duration=duration or transcript.duration,
            min_clip=settings.min_clip_seconds,
            max_clip=settings.max_clip_seconds,
            max_clips=settings.num_clips,
            chunk_start=chunk[0].start,
            chunk_end=chunk[-1].end,
        )
        # Une portion en erreur ne doit pas effacer les propositions déjà obtenues.
        try:
            agent = build_agent(settings, context)
            request = build_user_request(settings, context, extra_instruction)
            _run_agent_sync(agent, request, max_turns=max_turns, run_config=run_config)
        except Exception as exc:  # noqa: BLE001
            failures.append(exc)
        all_proposals.extend(context.proposals)

    if failures and not all_proposals:
        raise failures[0]
    return all_proposals, len(chunks)


@dataclass
class RefineContext:
    """Mémoire partagée entre l'agent d'affinage et ses outils."""

    transcript: Transcript
    clips: list[Clip]
    duration: float = 0.0
    min_clip: float = 20.0
    max_clip: float = 90.0
    refinements: list[ClipRefinement] = field(default_factory=list)
    finished: bool = False

    def clip(self, index: int) -> Clip | None:
        return next((clip for clip in self.clips if clip.index == int(index)), None)

    def add(self, refinement: ClipRefinement) -> int:
        """Enregistre l'affinage d'un extrait (un seul par index, le dernier gagne)."""
        for position, existing in enumerate(self.refinements):
            if existing.index == refinement.index:
                self.refinements[position] = refinement
                return len(self.refinements)
        self.refinements.append(refinement)
        return len(self.refinements)


def _build_refine_tools(context: RefineContext, *, strict: bool = True):
    """Outils de l'agent d'affinage (bornes précises, pic, hook)."""
    from agents import function_tool

    @function_tool(strict_mode=strict)
    def read_transcript(start: float, end: float) -> str:
        """Lit la transcription entre deux bornes (secondes) et la retourne horodatée."""
        return _read_transcript_window(context.transcript, context.duration, start, end)

    @function_tool(strict_mode=strict)
    def refine_clip(
        index: int,
        start: float | None = None,
        end: float | None = None,
        hook: str = "",
        title: str = "",
        reason: str = "",
        score: float | None = None,
        peak: float | None = None,
    ) -> str:
        """Enregistre l'affinage d'un extrait (bornes et pic en secondes absolues)."""
        clip = context.clip(int(index))
        if clip is None:
            valid = ", ".join(str(item.index) for item in context.clips)
            return f"Extrait #{index} inconnu (indices valides : {valid})."
        refinement = ClipRefinement(
            index=int(index),
            start=None if start is None else float(start),
            end=None if end is None else float(end),
            hook=str(hook or ""),
            title=str(title or ""),
            reason=str(reason or ""),
            score=None if score is None else float(score),
            peak=None if peak is None else float(peak),
        )
        context.add(refinement)
        new_start = clip.start if refinement.start is None else refinement.start
        new_end = clip.end if refinement.end is None else refinement.end
        detail = f"hook « {refinement.hook} »" if refinement.hook else "hook inchangé"
        return (
            f"Extrait #{refinement.index} affiné : {new_start:.1f}s → "
            f"{new_end:.1f}s, {detail}."
        )

    @function_tool(strict_mode=strict)
    def finish_refinement() -> str:
        """Signale la fin de l'affinage des extraits."""
        context.finished = True
        return f"Affinage terminé : {len(context.refinements)} extrait(s) affiné(s)."

    return [read_transcript, refine_clip, finish_refinement]


def build_refine_agent(settings: Settings, context: RefineContext):
    """Construit l'agent OpenAI Agents SDK chargé d'affiner hooks et moments forts."""
    from agents import Agent, ModelSettings

    return Agent(
        name="Highlight Refiner",
        instructions=refine_instructions_for(settings),
        model=resolve_model(settings),
        tools=_build_refine_tools(context, strict=settings.strict_tools),
        model_settings=ModelSettings(
            temperature=0.2,
            tool_choice="auto",
        ),
    )


def _clip_refine_context(
    clip: Clip,
    transcript: Transcript,
    duration: float,
    *,
    margin: float = 12.0,
    max_chars: int = 6000,
) -> str:
    """Transcription de l'extrait et de ses abords, horodatée en secondes."""
    start = max(0.0, clip.start - margin)
    end = clip.end + margin
    if duration:
        end = min(duration, end)
    lines = [
        f"[{segment.start:7.2f} → {segment.end:7.2f}] {segment.text}"
        for segment in transcript.window(start, end)
    ]
    text = "\n".join(lines) or "(aucun segment dans cette plage)"
    if len(text) > max_chars:
        head = text[: max_chars - 2000]
        tail = text[-1800:]
        text = f"{head}\n... (contexte tronqué) ...\n{tail}"
    return text


def build_refine_request(
    settings: Settings, context: RefineContext, extra_instruction: str = ""
) -> str:
    """Message utilisateur décrivant les extraits à affiner."""
    from .styles import get_style

    style = get_style(settings.style)
    duration = context.duration or context.transcript.duration
    blocks: list[str] = []
    for clip in context.clips:
        blocks.append(
            f"EXTRAIT #{clip.index} (index={clip.index})\n"
            f"- Bornes actuelles : {clip.start:.1f} s → {clip.end:.1f} s "
            f"({clip.duration:.1f} s)\n"
            f"- Titre actuel : {clip.title or '—'}\n"
            f"- Hook actuel : {clip.hook or '—'}\n"
            f"- Raison : {clip.reason or '—'}\n"
            f"- Score actuel : {clip.score:.2f}\n"
            f"- Transcription (extrait + contexte) :\n"
            f"{_clip_refine_context(clip, context.transcript, duration)}"
        )
    request = (
        "Affine les extraits suivants : précise leurs bornes (moment fort), leur pic, "
        "leur hook, leur titre, leur raison et leur score.\n\n"
        f"- Durée de la vidéo : {duration:.1f} s\n"
        f"- Durée d'un extrait : entre {context.min_clip:.0f} s et {context.max_clip:.0f} s\n"
        f"- Langue de rédaction de `hook`, `title` et `reason` : "
        f"{settings.language or 'la langue de la transcription'} "
        "(écris dans la langue du contenu : anglais si la transcription est en anglais, "
        "arabe si elle est en arabe)\n"
        f"- Style cible : {style.name} (hook : {style.hook_max_chars} caractères maximum)\n"
        f"- Nombre d'extraits à affiner : {len(context.clips)}\n\n"
        + "\n\n---\n\n".join(blocks)
    )
    if extra_instruction:
        request += f"\n\nConsignes complémentaires de l'utilisateur :\n{extra_instruction}\n"
    request += (
        "\nRappel : appelle `refine_clip` pour chaque extrait (secondes absolues, "
        "`peak` dans les bornes finales), puis `finish_refinement`."
    )
    return request


def run_refine_agent(
    transcript: Transcript,
    clips: list[Clip],
    settings: Settings,
    *,
    duration: float | None = None,
    extra_instruction: str = "",
    max_turns: int = 24,
) -> list[ClipRefinement]:
    """Exécute l'agent d'affinage et renvoie ses propositions par extrait."""
    from agents import RunConfig

    _export_credentials(settings)
    effective_duration = duration or max(
        [transcript.duration] + [clip.end for clip in clips]
    )
    context = RefineContext(
        transcript=transcript,
        clips=list(clips),
        duration=effective_duration,
        min_clip=settings.min_clip_seconds,
        max_clip=settings.max_clip_seconds,
    )
    agent = build_refine_agent(settings, context)
    request = build_refine_request(settings, context, extra_instruction)
    run_config = RunConfig(tracing_disabled=not settings.tracing)
    _run_agent_sync(agent, request, max_turns=max_turns, run_config=run_config)
    return list(context.refinements)


def parse_llm_json(payload: Any) -> list[ClipProposal]:
    """Extrait des propositions d'une réponse JSON éventuelle (mode structuré)."""
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        raw_items = payload.get("clips") or payload.get("proposals") or []
    elif isinstance(payload, str):
        try:
            parsed = json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            return []
        return parse_llm_json(parsed)
    else:
        return []

    proposals: list[ClipProposal] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        proposals.append(
            ClipProposal(
                start=start,
                end=end,
                title=str(item.get("title", "Extrait")),
                reason=str(item.get("reason", "")),
                score=float(item.get("score", 0.5) or 0.5),
                tags=[str(t) for t in (item.get("tags") or [])],
            )
        )
    return proposals

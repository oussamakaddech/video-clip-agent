# Changelog

Toutes les évolutions notables de **clipagent** sont consignées dans ce fichier.

Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le
projet adhère au [Semantic Versioning](https://semver.org/lang/fr/).

## [0.1.0] — 2026-12-20

Première version publique complète : agent IA de clipping vidéo (VOD longue →
extraits verticaux 9:16 sous-titrés) avec interface web, boîte à outils GTA 6,
Shorts scriptés et automatisation YouTube.

### Ajouté

- **Pipeline de clipping** : transcription SRT/VTT → sélection des moments forts
  → validation pure → rendu FFmpeg → rapport JSON/Markdown + best-of.
- **Mode navigateur** (Playwright, Edge/Chrome) : storyboard de la VOD, chat
  replay Kick, capture ciblée des seules fenêtres utiles, Whisper local — la VOD
  complète n'est jamais téléchargée.
- **Téléchargement ciblé** (yt-dlp) : VOD complète, audio seul ou sections
  horaires (`--sections`).
- **4 stratégies de sélection** : agent LLM (OpenAI Agents SDK + outils),
  narrative (TextTiling d'après ClipsAI), heuristique, visuelle (mouvement).
- **Validation déterministe** (`selection.py`) : bornes sur fins de phrases,
  durées, recouvrement, diversité des sujets, ancrage du hook.
- **Fournisseurs IA compatibles OpenAI** : OpenAI, NVIDIA NIM, Ollama, vLLM,
  Together, Groq, avec sélection automatique du meilleur modèle
  (`clipagent pick-model`).
- **Styles visuels** : `default`, `tiktok`, `hype`, `podcast`, `clean`, `reels`,
  `arabic` (RTL libass), hook TikTok, zoom, karaoké, face cam (OpenCV YuNet),
  étalonnage, netteté, audio loudnorm.
- **Interface web + API FastAPI** : tâches en threads, suivi SSE, historique
  persistant, téléchargements, édition des titres/hooks, comparateur de styles,
  réglages avancés (IA, Whisper, OpenCV, ffmpeg), thème clair/sombre.
- **Boîte à outils GTA 6** (`scripts/gta6.py`) : découverte de sources, scoring
  des moments, cadrages `fill` / `blur` / `facecam`, style Vice City, contrôle
  qualité, crédit créateur.
- **Formats de Shorts avancés** : shorts scriptés voix off (`gta6_short.py`),
  édit paroles mot par mot (`lyric_edit.py`), montage hype sur le beat
  (`hype_edit.py`, `hype_beats.py`), short narratif illustré avec voix off
  edge-tts (`story_short.py`).
- **Automatisation YouTube** : gestionnaire de chaîne et audit SEO 2026
  (`scripts/yt_manager.py`), file d'attente OAuth et publication planifiée
  heure US (`scripts/yt_upload.py`).
- **Documentation** : README complet, guide pas à pas, analyses GTA 6 / ClipsAI,
  `AGENTS.md` pour les agents de code, FAQ et vue d'ensemble en anglais.
- **Qualité** : 326 tests pytest sans réseau ni binaire externe requis,
  workflow CI (tests, pyflakes, build, rendu ffmpeg de bout en bout), workflow
  de release automatique, gabarits d'issues/PR, politique de sécurité,
  Dependabot, fichier `CITATION.cff`.

### Corrigé

- Détection de la webcam (YuNet) par mobilité pour écarter les visages figés.
- Gestion des fragments webm et des deux référentiels de temps ASS.
- Repli sans clé API (narratif puis heuristique) — le pipeline n'échoue jamais
  à cause du LLM.
- Compatibilité wheels : inclut `clipagent.api`, les assets web et les modèles
  de détection du visage.
- Compatibilité Python 3.10/3.11 des f-strings ASS (hook avec boîte de fond).

[0.1.0]: https://github.com/oussamakaddech/video-clip-agent/releases/tag/v0.1.0

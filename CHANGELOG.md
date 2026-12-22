# Changelog

Toutes les évolutions notables de **clipagent** sont consignées dans ce fichier.

Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le
projet adhère au [Semantic Versioning](https://semver.org/lang/fr/).

## [Non publié]

### Ajouté

- **Montage dynamique** (`clipagent/editing.py`, logique pure testée) :
  resserrement des silences (jump cuts), plans caméra multiples
  (`full`, `cam-bottom`, `pip`, `split`, `blur`), punch-in avec point de focus
  et coupes calées sur les débuts de phrase.
- **Modes caméra** `--camera-mode static|auto|dynamic|off|facecam`
  (`CLIPAGENT_CAMERA_MODE`), aussi disponibles dans l'API, le service et
  l'interface web ; `--tighten-silences/--no-tighten-silences`.
- **Nouveaux styles** `gaming` (face cam en bandeau, liseré, punch-ins, karaoké
  vert néon, silences resserrés) et `punch` (montage serré sans caméra, karaoké
  rouge).
- **Accroche** : `hook_emphasis` colorise le mot le plus fort (≥ 3 mots),
  scoring heuristique enrichi (question, chiffre, mot fort) et suppression des
  formules d'ouverture creuses ; consignes LLM renforcées.
- **Sous-titres** : recalage sur le temps de sortie du montage et position
  `\an2\pos(...)` par plan (marge bandeau caméra, PiP coin, plein cadre).
- **Face cam** : échantillonnage dans l'extrait (et non au début de la vidéo),
  agrégation médiane des détections, panneau webcam dans les quatre coins,
  liseré optionnel par style.
- **Rendu multi-plans** `build_edit_command` : un input par morceau, seek
  d'entrée ou `trim`/`atrim` pour les fragments webm, concat vidéo/audio puis
  filtres globaux ; `clip.edit` sérialisé dans le plan JSON.
- 48 nouveaux tests (374 au total) : `tests/test_editing.py`, montage, styles,
  hook, face cam, CLI/API/config.
- **Affinage IA des hooks et moments forts** : second agent (`Highlight
  Refiner`, outils `read_transcript`/`refine_clip`/`finish_refinement`) lancé
  après une sélection LLM réussie (ou via `clipagent refine`) ; validation pure
  dans `clipagent/refinement.py` (bornes calées sur les phrases, durées,
  dérive, chevauchement ≥ 35 %, pic dans l'extrait, hook nettoyé/tronqué) ;
  champ `peak` (vignette au pic) et `refined` dans le plan JSON ; options
  `--refine/--no-refine`, `CLIPAGENT_REFINE`, API/web. Repli sans erreur :
  extraits conservés + avertissement.

### Réglage

- **Synchronisation image** : toutes les bornes du plan de montage sont
  quantifiées sur la grille `fps` (`quantize_timeline`, `quantize_shots`), et
  chaque morceau rendu est borné à un nombre entier d'images côté vidéo
  (`trim=end_frame`) comme côté audio (`atrim`) — plus de dérive son/image ni
  de sous-titres sur les montages multi-plans longs.
- **Coupes caméra** : lorsque aucun début de phrase n'est dans la fenêtre
  idéale, la coupe se cale sur le début de phrase le plus proche (±0,8 s)
  plutôt que de tomber au milieu d'un mot.
- **Karaoké** : le mot surligné restaure la couleur et l'échelle de base sans
  `\r`, qui effaçait le repositionnement `\an2\pos(...)` par plan.
- **Styles** : `tiktok` et `reels` resserrent aussi les silences ; les accroches
  heuristiques conservent la ponctuation forte (`?`, `!`, `…`).
- 6 tests supplémentaires (380 au total).

### Affinage IA

- 22 nouveaux tests (402 au total) : `tests/test_refinement.py` (validation
  pure, rejets, chevauchements, hook, pic, agent d'affinage, pipeline, CLI/API).

### Corrigé

- Un visage détecté hors de l'extrait (ou une détection aberrante) ne fausse
  plus le cadrage de la face cam.
- Le chemin de rendu historique reste identique pour les styles `static` sans
  coupe de silence (`edit_plan.needs_edit == False`).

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

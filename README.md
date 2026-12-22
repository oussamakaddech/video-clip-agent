<p align="center">
  <img src="docs/assets/banner.svg" alt="clipagent — AI video clipping agent" width="100%">
</p>

# clipagent — Agent IA de clipping vidéo

[![CI](https://github.com/oussamakaddech/video-clip-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/oussamakaddech/video-clip-agent/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/oussamakaddech/video-clip-agent?color=ff2e88&label=release)](https://github.com/oussamakaddech/video-clip-agent/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-402%20passing-brightgreen.svg)](#tests)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

**Agent IA de clipping vidéo** : transformez une **VOD longue** (Kick, YouTube,
Twitch) ou un fichier local en **extraits courts verticaux 9:16** sous-titrés,
avec accroche TikTok, face cam et légende prête à publier — pour **TikTok**,
**YouTube Shorts** et **Instagram Reels**.

> 🇬🇧 **English** — clipagent is an open-source AI video clipping agent that
> analyzes long VODs directly in Edge/Chrome (no full download), selects the
> best highlights with OpenAI Agents SDK or NVIDIA NIM, transcribes locally
> with Whisper and renders 1080×1920 subtitled Shorts with TikTok hooks, facecam
> and karaoke captions. It ships with a FastAPI web UI, a modular FFmpeg renderer
> and a YouTube SEO/publishing toolkit. Read the [English overview](README.en.md).

<p align="center">
  <a href="#-démarrage-rapide">Démarrage rapide</a> ·
  <a href="#-fonctionnalités">Fonctionnalités</a> ·
  <a href="GUIDE_ETAPES.md">Guide pas à pas</a> ·
  <a href="docs/">Documentation</a> ·
  <a href="https://github.com/oussamakaddech/video-clip-agent/releases">Releases</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

---

## Table des matières

- [Pourquoi clipagent ?](#pourquoi-clipagent-)
- [Pipeline](#pipeline)
- [Installation](#installation)
- [Démarrage rapide](#-démarrage-rapide)
  - [Mode navigateur — sans télécharger la VOD](#-mode-navigateur--analyser-une-vod-sans-la-télécharger)
  - [Interface web + API](#-interface-web--api)
  - [Parcours livestream (Kick / VOD longue)](#parcours-livestream-kick--vod-longue)
  - [Parcours classique (fichier local)](#parcours-classique-fichier-local)
- [Fonctionnalités](#-fonctionnalités)
  - [Sélection des moments forts](#sélection-des-moments-forts)
  - [Affinage IA des hooks et moments forts](#affinage-ia-des-hooks-et-moments-forts)
  - [Styles visuels, hook TikTok et arabe](#styles-visuels-hook-tiktok-et-arabe-rtl)
  - [Face cam format « streamer »](#face-cam--format-streamer-contenu--caméra)
  - [Autres fournisseurs d'IA](#utiliser-une-autre-ia-nvidia-ollama-vllm)
  - [Réglages de qualité](#réglages-de-qualité-actifs-par-défaut)
  - [Sorties](#sorties-output)
- [Interface web et API](#-interface-web--api)
- [Boîte à outils GTA 6 et formats de Shorts](#-boîte-à-outils-gta-6-et-formats-de-shorts)
- [Automatisation YouTube (SEO 2026, file US)](#-automatisation-youtube-seo-2026-prime-time-us)
- [Tests et CI](#tests-et-ci)
- [Structure du projet](#structure-du-projet)
- [Documentation](#documentation)
- [FAQ](#faq)
- [Contribuer](#contribuer)
- [Sécurité](#sécurité)
- [Licence et citation](#licence-et-citation)

---

## Pourquoi clipagent ?

- **Aucun téléchargement de VOD complète** : le mode navigateur lit la VOD dans
  Edge/Chrome, mesure le mouvement et le chat replay, puis ne capture que les
  fenêtres utiles (quelques dizaines de Mo au lieu de plusieurs Go).
- **Le LLM propose, le code valide** : bornes, durées, doublons, recouvrement et
  diversité passent par `clipagent/selection.py`, logique pure couverte par des
  tests. Une réponse d'IA fantaisiste ne peut pas produire un clip incohérent.
- **Fonctionne sans clé API** : repli narratif (TextTiling d'après ClipsAI) puis
  heuristique. Le pipeline n'échoue jamais à cause du LLM.
- **100 % local possible** : Whisper local, Whisper/ffmpeg détectés
  automatiquement, providers compatibles OpenAI (OpenAI, NVIDIA NIM, Ollama,
  vLLM, Together, Groq).
- **Prêt à publier** : accroches TikTok, sous-titres karaoké, face cam du
  streamer (OpenCV YuNet), pause dynamique, styles dédiés, crédit du créateur.
- **Interface web moderne** : assistant en 3 étapes, suivi SSE en direct,
  historique persistant, comparateur de styles, réglages avancés.
- **Formats viraux** : shorts scriptés voix off, édit paroles mot à mot, montage
  hype sur le beat, short narratif illustré.
- **Automatisation YouTube** : audit de chaîne, audit SEO 2026, veille virale,
  production et file d'attente OAuth avec créneaux prime-time US.

## Pipeline

```mermaid
flowchart LR
    A[VOD Kick / YouTube / Twitch<br/>ou fichier local] --> B{Collecte}
    B -->|Navigateur Edge/Chrome| C[Storyboard + chat replay<br/>capture ciblée]
    B -->|yt-dlp| D[Téléchargement ciblé<br/>ou fichier local]
    C --> E[Transcription Whisper locale]
    D --> E
    E --> F[Sélection des moments forts<br/>LLM · narrative · heuristique · visuelle]
    F --> G[Validation pure<br/>bornes · durées · doublons · diversité]
    G --> H[Rendu FFmpeg 1080×1920<br/>sous-titres · hook · face cam · karaoké]
    H --> I[clips_plan.json / .md<br/>vignettes · best-of.mp4]
```

```
video.mp4 + transcript.srt
        │
        ├─ 1. Transcript      (parsing SRT/VTT, fenêtrage, recalage sur les phrases)
        ├─ 2. Agent OpenAI    (outils : read_transcript / propose_clip / finish_selection)
        ├─ 3. Validation      (bornes, durées, doublons, recouvrement — logique pure)
        ├─ 4. Rendu FFmpeg    (coupe + recadrage 9:16 + sous-titres + vignette)
        └─ 5. Rapport         (clips_plan.json / clips_plan.md + best-of.mp4)
```

---

## Installation

Prérequis : **Python 3.10+** et **FFmpeg** (ou `imageio-ffmpeg`, détecté
automatiquement).

```powershell
git clone https://github.com/oussamakaddech/video-clip-agent.git
cd video-clip-agent

# Environnement virtuel
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Installation développement (tous les extras)
pip install -e ".[dev]"
```

Extras disponibles : `.[web]` (FastAPI + interface), `.[whisper]` (faster-whisper
local), `.[browser]` (Playwright pour le mode navigateur), `.[download]`
(yt-dlp), `.[dev]` (tests + outils).

FFmpeg (Windows) :

```powershell
winget install Gyan.FFmpeg        # puis rouvrir le terminal
```

ou, sans installation système : `pip install imageio-ffmpeg` (le projet le
détecte automatiquement, binaire embarqué avec libass → filtre `subtitles`).

Clé API (optionnelle — sans elle, le projet fonctionne en sélection narrative
ou heuristique) :

```powershell
Copy-Item .env.example .env
# puis renseigner OPENAI_API_KEY=sk-... (ou NVIDIA NIM / Ollama, voir plus bas)
```

Diagnostic rapide de l'environnement :

```powershell
clipagent doctor
```

---

## 🚀 Démarrage rapide

### 🥇 Mode navigateur — analyser une VOD **sans la télécharger**

```powershell
clipagent browse --url "https://kick.com/<pseudo>/videos/<id>" --output output_kick
```

Le projet ouvre la VOD dans **Edge/Chrome**, la balaie, capture uniquement les
fenêtres utiles, transcrit l'audio en local et rend les clips verticaux.
Aucun téléchargement de la VOD complète (plusieurs Go) : quelques dizaines de Mo.

```
storyboard (1 image / 60 s, mouvement mesuré dans la page)
   → pics de mouvement → fenêtres candidates
   → chat replay lu dans le DOM (signal sémantique gratuit)
   → capture AUDIO seule (≈ 250 Ko / 30 s) → transcription Whisper locale
   → l'agent LLM choisit les extraits (titre + hook)
   → capture AUDIO+VIDÉO des seuls extraits retenus
   → ffmpeg : 1080×1920 + sous-titres + hook
```

> **Edge ou Chrome obligatoire** : le Chromium de Playwright n'a pas les codecs
> H.264 (Kick sert en HLS/H.264). Le projet tente `msedge`, puis `chrome`.

Options utiles : `--step 60` (pas du storyboard), `--candidates 8`,
`--window 35`, `--num-clips 6`, `--whisper tiny|base|small`, `--language fr`,
`--style tiktok`, `--channel auto|msedge|chrome`, `--headed`.

Re-sélectionner et re-rendre **sans rien re-capturer** (≈ 30 s au lieu de 25 min) :

```powershell
clipagent plan --transcript output\candidates.srt --output output --num-clips 6
clipagent finalize --plan output\clips_plan.json --fragments output\work --output output --style tiktok
```

### 🌐 Interface web + API

```powershell
pip install -e ".[web]"
clipagent-server                     # http://127.0.0.1:8765
```

L'interface permet de **lancer un clipping depuis le navigateur** : source
(URL / fichier / transcription), style, langue, nombre et durée des extraits,
consigne libre — puis de **suivre l'avancement en direct** (journal, barre de
progression) et de **prévisualiser/télécharger** chaque extrait ainsi que la
vidéo best-of.

### Parcours livestream (Kick / VOD longue)

```powershell
# 1. Télécharger la VOD (ou audio seul / sections ciblées)
clipagent fetch --url "https://kick.com/xxx/videos/123456" --out downloads

# 2. Transcrire en local (Whisper)
clipagent transcribe --video .\downloads\vod.mp4 --output .\vod.srt --model small --language fr

# 3. Sélectionner les moments forts (12 extraits par défaut)
clipagent plan --video .\downloads\vod.mp4 --transcript .\vod.srt --output output --profile livestream

# 4. Rendre les extraits verticaux
clipagent render --plan output\clips_plan.json --video .\downloads\vod.mp4 --transcript .\vod.srt --output output
```

> **VOD de plusieurs heures** : la transcription est découpée en portions
> (12 000 caractères) analysées une par une par l'agent, puis les propositions
> sont fusionnées, dédoublonnées et triées. `--max-chunks` borne le nombre de
> portions analysées (12 par défaut) pour maîtriser le nombre d'appels LLM.
> Connexion faible : `--audio-only` ou `--sections "120-180,900-940"`.

### Parcours classique (fichier local)

```powershell
# a) Analyser une vidéo + transcription (sans rendre)
clipagent plan --video .\ma-video.mp4 --transcript .\ma-video.srt --output output

# b) Analyse + rendu complet
clipagent run --video .\ma-video.mp4 --transcript .\ma-video.srt --output output

# c) Rendre un plan déjà validé (relance, correction manuelle du JSON)
clipagent render --plan output\clips_plan.json --video .\ma-video.mp4 --output output

# d) Transcrire automatiquement (Whisper local, optionnel)
pip install faster-whisper
clipagent transcribe --video .\ma-video.mp4 --output .\ma-video.srt --model small

# e) Métadonnées d'une vidéo
clipagent info --video .\ma-video.mp4
```

Options principales :

| Option | Défaut | Rôle |
|---|---|---|
| `--num-clips` | 5 | nombre d'extraits |
| `--min-clip` / `--max-clip` | 20 s / 90 s | durée d'un extrait |
| `--aspect` | `9:16` | format de sortie (`9:16`, `16:9`, `1:1`) |
| `--model` | `gpt-4o-mini` | modèle LLM (tout modèle compatible OpenAI) |
| `--instruction` | — | consigne libre (« cible les passages techniques »…) |
| `--profile` | `default` | préréglage : `livestream` (12 extraits), `podcast`, `short` |
| `--selection` | `auto` | `auto`, `llm`, `narrative`, `heuristic` |
| `--style` | `default` | style visuel (`tiktok`, `gaming`, `punch`, `streamer`, `arabic`…) |
| `--camera-mode` | celui du style | `static`, `auto`, `dynamic`, `off`, `facecam` (voir « Montage dynamique ») |
| `--tighten-silences` / `--no-tighten-silences` | celui du style | coupe les blancs trop longs (jump cuts) |
| `--no-subtitles` | off | désactive l'incrustation des sous-titres |
| `--ffmpeg` | auto | chemin explicite de ffmpeg |

> Les mêmes options existent en variables d'environnement
> (`CLIPAGENT_CAMERA_MODE`, `CLIPAGENT_TIGHTEN_SILENCES`), dans l'API
> (`camera_mode`, `tighten_silences`) et dans les réglages de l'interface web.

### Profils

| Profil | Extraits | Durée min–max | Usage |
|---|---|---|---|
| `default` | 5 | 20–90 s | usage général |
| `short` | 3 | 15–45 s | TikTok / Reels |
| `podcast` | 6 | 30–120 s | extraits plus longs |
| `livestream` | 12 | 25–90 s | VOD de live (beaucoup de pics) |

### Sélection automatique du modèle d'IA

Plutôt que de nommer un modèle à la main, le projet **cherche et classe** lui-même
les modèles disponibles sur le endpoint :

```bash
clipagent pick-model --provider nvidia --limit 6          # sonde + classement
clipagent pick-model --provider nvidia --set-default      # écrit le gagnant dans .env
```

Le principe : on interroge `/models` du fournisseur, on écarte ce qui ne sait pas
utiliser d'outils (embeddings, garde-fous, parseurs, modèles de vision), puis on
**sonde** chaque candidat sur une vraie micro-tâche de clipping (appel
`propose_clip`) en notant succès, qualité des bornes/titre/hook et latence.

> Les modèles « raisonneurs » (Nemotron) consomment beaucoup de tokens avant
> d'appeler un outil : la sonde désactive la réflexion (`enable_thinking: false`)
> et alloue 1024 tokens, sinon le modèle est faussement éliminé.

Le classement est **mis en cache 24 h** (`%LOCALAPPDATA%\clipagent\model_bench.json`).
Côté interface : bouton **« 🔎 Trouver le meilleur modèle »** dans les réglages
avancés, qui affiche le classement (score, latence) et permet de retenir un modèle.

---

## ✨ Fonctionnalités

### Sélection des moments forts

Sans clé API, l'agent ne découpe pas au hasard : il cherche les **changements
de sujet** dans la transcription et pose les bornes sur des fins de phrases.
L'algorithme est le TextTiling de ClipsAI (`docs/clipsai-analyse.md`), porté en
Python pur — aucun modèle, aucun réseau, quelques millisecondes.

| `--selection` | Comportement |
|---|---|
| `auto` (défaut) | LLM si `OPENAI_API_KEY`, sinon narratif, sinon heuristique |
| `llm` | agent uniquement (repli narratif si l'agent échoue) |
| `narrative` | TextTiling uniquement |
| `heuristic` | fenêtre glissante (ancien repli, conservé pour comparer) |

Le mode retenu apparaît dans le rapport : `mode: llm`, `narrative`, `heuristic`
ou `visuel`.

**Les 5 leviers de qualité** :

| Levier | Effet |
|---|---|
| **Ancrage hook** | le début du clip est déplacé vers la première phrase vraiment « accrocheuse » (question, chiffre, annonce) |
| **Diversité** | deux extraits qui racontent la même chose (titres trop proches) sont écartés |
| **Chat replay** | une vague de messages signale un moment fort ; le chat est aussi fourni à l'IA comme contexte |
| **Fenêtres espacées** | les candidats couvrent toute la durée du live, pas seulement le début |
| **Score composite** | le classement combine image (55 %) **et** communauté (45 %), pas seulement le mouvement |

### Affinage IA des hooks et moments forts

Quand la sélection a été faite par l'agent LLM, un **second agent dédié**
(`Highlight Refiner`, dans `clipagent/llm.py`) relit chaque extrait avec son
contexte et **précise** :

- les **bornes** du moment fort (début sur la phrase qui accroche, fin sur la
  chute — sans jamais couper une phrase) ;
- le **pic** (`peak`, instant le plus fort dans l'extrait) : il sert de
  vignette (`render_thumbnail`) et est visible dans le rapport ;
- le **hook**, le **titre**, la **raison** et le **score**.

Comme pour la sélection, **le LLM ne fait que proposer** :
`clipagent/refinement.py` (logique pure, testée) valide tout avant
application — bornes dans la vidéo, calage sur les phrases, durée
`min_clip`/`max_clip`, dérive maximale par rapport à l'extrait d'origine,
chevauchement entre extraits (≥ 35 % rejeté), pic dans les bornes, hook
nettoyé et tronqué à la longueur du style. Un refus partiel ne bloque jamais :
l'extrait d'origine est conservé et l'avertissement est écrit dans le rapport.

```powershell
# actif par défaut (désactiver : --no-refine ou CLIPAGENT_REFINE=false)
clipagent plan --transcript .\vod.srt --refine

# affiner un plan existant, sans le re-sélectionner
clipagent refine --plan output\clips_plan.json --transcript .\vod.srt --style tiktok
```

Le mode navigateur (`clipagent browse`) et l'API/web exposent la même option
(`refine`). Sans clé API ou en cas de panne du LLM, les extraits sont conservés
tels quels avec un avertissement. Le champ `refined` du plan JSON indique si
l'affinage a été appliqué.

### Styles visuels, hook TikTok et arabe (RTL)

```powershell
clipagent render --plan output\clips_plan.json --video .\ma-video.mp4 --transcript .\ma-video.srt --style tiktok
```

| Style | Hook | Zoom | Sous-titres | Usage |
|---|---|---|---|---|
| `default` | oui | non | blancs, 48 px | usage général |
| `tiktok` | oui, en haut, mot d'accent | 1,08 | karaoké, 62 px | format short |
| `gaming` | oui, en haut, mot d'accent | 1,09 + punch-ins | karaoké vert néon, 62 px | stream / jeu, face cam dynamique |
| `punch` | oui, en haut, mot d'accent | 1,06 + punch-ins | karaoké rouge, 64 px | montage serré **sans** face cam |
| `hormozi` | oui, pop jaune | 1,08 | 2-3 mots capitales, 76 px | style viral |
| `neon` | oui, rose électrique | 1,08 | karaoké rose, 70 px | cyber / phonk |
| `hype` | oui, centré, jaune | 1,12 | capitales, 60 px | moments forts |
| `streamer_pro` | oui, cyan | non | karaoké, 58 px | layout caméra 56 / 44 + liseré |
| `reels` | oui, en haut | 1,05 | pop, 56 px | Reels / Shorts |
| `glass` | oui, boîte sombre | 1,04 | pilule claire, 54 px | fonds clairs / chargés |
| `story` | oui, ambre | 1,04 | crème, 58 px | narration ciné |
| `podcast` | non | 1,03 | discrets, 46 px | extrait sobre |
| `clean` | non | non | fins, 42 px | minimal |
| `arabic` | oui, en haut | non | gras, RTL, 54 px | contenu arabe |

Chaque style contrôle : le recadrage, le zoom progressif, la police, la taille,
la couleur, le contour, la position et le fond des sous-titres **et** de
l'accroche, mais aussi le **mode caméra**, le **resserrement des silences**,
l'**accent du hook** et la **bordure de la face cam**. Tout est défini dans
`clipagent/styles.py`.

### Montage dynamique : silences, caméra, punch-in

Un extrait n'est plus un plan unique : `clipagent/editing.py` (logique pure,
testée) construit un **plan de montage** à partir de la transcription :

- **Silences resserrés** (`tighten_silences`, activé par `tiktok`, `reels`,
  `gaming`, `punch`, `hype`, `hormozi`) : les blancs de plus de ~0,85 s sont
  réduits à ~0,3 s, tête et queue comprises. La parole n'est jamais coupée ;
  les sous-titres sont recalés sur le temps de sortie.
- **Synchronisation à l'image** : toutes les bornes du plan sont quantifiées
  sur la grille `fps` (arrondi vers l'extérieur pour ne pas couper un mot). Le
  rendu concatène des morceaux vidéo **et** audio de durée strictement égale
  (`trim=end_frame`, `atrim`) : pas de dérive son/image sur les extraits longs,
  et les sous-titres restent calés sur les coupes.
- **Caméra dynamique** (`camera_mode`) :
  - `static` : un seul cadrage, celui du style (chemin historique, rendu
    identique octet pour octet) ;
  - `auto` : ouvre sur la caméra du streamer pendant l'accroche, puis alterne
    contenu plein cadre, punch-in et retours caméra, coupes calées sur les
    débuts de phrase (repli sur le début de phrase le plus proche plutôt que
    de couper au milieu d'un mot) ;
  - `dynamic` : même logique avec un rythme plus serré (~4 s par plan) ;
  - `off` : aucun plan caméra, même si le style l'autorise ;
  - `facecam` : garde le layout caméra du style du début à la fin.
- **Quatre cadrages** par plan : `full` (plein cadre, zoom punch-in
  optionnel avec point de focus), `cam-bottom` (contenu en haut, caméra en bas),
  `pip` (caméra en cercle/rectangle avec liseré) et `split` (2/3 – 1/3).
- **Sous-titres repositionnés par plan** : marge basse adaptée au cadrage actif
  (bande caméra, PiP coin, plein cadre) via `\an2\pos(...)` ; le karaoké
  restaure explicitement la couleur de base du mot surligné (sans `\r`, qui
  effacerait la position du plan).

Exemple :

```powershell
clipagent browse --url https://kick.com/... --style gaming --camera-mode dynamic --tighten-silences
clipagent run --video v.mp4 --transcript v.srt --style punch --no-tighten-silences
```

**Hook TikTok** : l'agent rédige une **accroche de 4 à 9 mots**, affichée
pendant les 3 premières secondes en gros en haut de l'image (`--no-hook` pour
désactiver, `--hook-duration 4` pour la durée). La police s'auto-cale pour ne
jamais déborder.

**Arabe (RTL)** : le prompt passe en arabe (`title`, `reason`, `hook`), le style
`arabic` est choisi automatiquement pour `ar`, `fa`, `he`, `ur`, et le rendu
passe par **libass** (shaping et ordre droite-à-gauche corrects, `؟` compris).

### Face cam — format « streamer » (contenu + caméra)

Format de référence : le contenu occupe le haut, la **caméra du streamer en
plein cadre** occupe le bas. Le visage est **redétecté** (OpenCV YuNet) dans la
source, la région caméra est isolée puis redimensionnée sur la bande basse.

```
┌──────────────────────┐
│  accroche TikTok     │  ← 3 premières secondes
│  contenu (16:9)      │  ← 56 % du haut (couvre la zone)
│  sous-titres         │
├──────────────────────┤
│  caméra du streamer  │  ← 44 % du bas, plein cadre
│  (plein cadre)       │
└──────────────────────┘
```

- style `streamer` : exactement ce layout (56 / 44) ;
- style `tiktok` : même layout + accroche plus affirmée ;
- style `gaming` : même layout + liseré caméra, changements de caméra et punch-ins ;
- style `streamer_pro` : 56 / 44 + liseré de 4 px et karaoké cyan ;
- styles `podcast` / `clean` : pas de face cam ;
- `--no-subtitles` : rend la vidéo **sans** sous-titres ;
- `--logo logo.png` : badge image posé en haut à gauche.

Le visage est échantillonné **dans l'extrait** (pas au début de la vidéo), les
détections sont agrégées par **médiane** (un faux positif ou une résolution
adaptative ne fait plus dériver le cadrage), et le panneau webcam est cherché
dans les **quatre coins** (dont le coin haut, pour les streamers qui y placent
leur caméra).

Un stream contient souvent d'autres visages (illustrations d'un site, photos).
Le projet retient la face **la plus persistante ET la plus mobile** : une vraie
webcam bouge entre deux images, une illustration reste figée.

**Accroche** : en plus du scoring heuristique (question, chiffre, mot fort),
`hook_from_transcript` retire les formules d'ouverture creuses (« bonjour à
tous… ») et conserve la ponctuation forte (`?`, `!`, `…`) de la phrase retenue.
Les styles avec `hook_emphasis` colorisent le **mot le plus fort** de
l'accroche (chiffre, mot-clé, sinon le dernier mot fort) — uniquement à partir
de 3 mots, pour ne pas dénaturer une accroche courte.

### Utiliser une autre IA (NVIDIA, Ollama, vLLM…)

Tout endpoint compatible OpenAI fonctionne. Le projet bascule tout seul sur
l'API **Chat Completions** quand une `base_url` est fournie.

```powershell
# NVIDIA NIM (clé nvapi-… depuis https://build.nvidia.com)
clipagent plan --video .\ma-video.mp4 --transcript .\ma-video.srt `
  --base-url https://integrate.api.nvidia.com/v1 `
  --model meta/llama-3.1-70b-instruct `
  --api-key nvapi-XXXXXXXX `
  --non-strict-tools
```

| Fournisseur | `--base-url` | modèle conseillé |
|---|---|---|
| OpenAI | (défaut) | `gpt-4o-mini`, `gpt-4o` |
| NVIDIA NIM | `https://integrate.api.nvidia.com/v1` | `meta/llama-3.1-70b-instruct`, `qwen/qwen2.5-coder-32b-instruct` |
| Ollama (local) | `http://localhost:11434/v1` | `qwen2.5:14b`, `llama3.1:8b` |
| vLLM (local) | `http://localhost:8000/v1` | nom du modèle servi |
| Together / Groq | `https://api.together.xyz/v1`, `https://api.groq.com/openai/v1` | `meta-llama/…`, `llama-3.3-70b-versatile` |

> `--non-strict-tools` : certains endpoints refusent le schéma JSON strict des
> outils. Variables équivalentes : `CLIPAGENT_BASE_URL`, `CLIPAGENT_MODEL`,
> `CLIPAGENT_CHAT_COMPLETIONS`, `CLIPAGENT_STRICT_TOOLS`.

### Réglages de qualité (actifs par défaut)

| Réglage | Valeur | Pourquoi |
|---|---|---|
| `unsharp=5:5:0.6` | après l'agrandissement | une source 360p/480p montée en 1080×1920 est molle : l'accentuation rend le texte lisible |
| `eq=contrast=1.06:brightness=0.012:saturation=1.08` | léger | les écrans de stream sont ternes |
| `libx264 -crf 18 -preset slow -profile:v high` | CRF 18 | ~30 % de détails en plus |
| `-r 30` | constant | évite les à-coups de cadence |
| `aac 192k / 48 kHz` + loudnorm | audio | voix plus nette et niveau homogène |
| Whisper `small` | sous-titres | `--whisper small` : bien plus fiable que `tiny` |

### Sorties (`output/`)

| Fichier | Contenu |
|---|---|
| `clips_plan.json` | plan machine-readable (bornes, titres, scores, chemins) |
| `clips_plan.md` | rapport lisible, tableau + justification de chaque extrait |
| `<video>_01_<titre>.mp4` | extrait vertical (1080×1920), sous-titré |
| `<video>_01.jpg` | vignette de couverture |
| `<video>_best_of.mp4` | concaténation de tous les extraits |

---

## 🖥️ Interface web et API

```powershell
pip install -e ".[web]"
clipagent-server                     # http://127.0.0.1:8765
```

### API HTTP

| Méthode | Route | Rôle |
|---|---|---|
| `GET` | `/api/health` | état du service (ffmpeg, Whisper, OpenCV, IA, disque) |
| `GET` | `/api/styles` | catalogue des styles et des profils |
| `POST` | `/api/jobs` | crée une tâche → `{id}` |
| `GET` | `/api/jobs` | liste des tâches |
| `GET` | `/api/jobs/{id}` | état détaillé (progression, journal, extraits) |
| `DELETE` | `/api/jobs/{id}` | annule / supprime une tâche |
| `GET` | `/api/jobs/{id}/events` | suivi en direct (Server-Sent Events) |
| `GET` | `/api/jobs/{id}/clips/{n}` | télécharge un extrait (MP4) |
| `GET` | `/api/jobs/{id}/best-of` | télécharge la vidéo best-of |
| `GET` | `/api/jobs/{id}/report` | rapport Markdown |
| `GET` | `/api/jobs/{id}/usage` | taille des artefacts sur disque |
| `POST` | `/api/upload` | téléverse une vidéo / transcription |
| `POST` | `/api/jobs/{id}/compare` | compare un extrait dans plusieurs styles |
| `PATCH` | `/api/jobs/{id}/clips/{index}` | édite titre / accroche |
| `GET/POST` | `/api/config` | lit / écrit la configuration `.env` |
| `GET` | `/api/options`, `/api/models`, `/api/provider` | catalogues et diagnostic fournisseur |

Exemple :

```bash
curl -X POST http://127.0.0.1:8765/api/jobs \
  -H "Content-Type: application/json" \
  -d '{"url":"https://kick.com/…/videos/…","style":"streamer","num_clips":6,"render":true}'
```

Chaque tâche tourne dans un **thread** dédié : l'API reste responsive, et le
progrès est poussé en direct vers l'interface (SSE).

### Interface web

- **Thème clair / sombre** (bouton 🌙, mémorisé) — variables CSS.
- **Pastilles d'état** en direct : IA, ffmpeg, Whisper, OpenCV, modèle utilisé.
- **Assistant en 3 étapes** (source → réglages → lancement).
- **Suivi en direct** : barre de progression animée, journal horodaté, 4 métriques.
- **Résultats** : cartes vidéo 9:16 (badge n°, durée, titre, score, accroche),
  encart *Best-of*, bouton « tout télécharger », téléchargement ZIP.
- **Tableau de bord**, **timeline** cliquable, **fiche extrait**, **historique**.
- **Comparateur de styles** : rend le même extrait dans 4 styles côte à côte.
- **Édition inline** des titres et accroches (`contenteditable` + API).
- **Réglages avancés** : IA, Whisper, OpenCV, ffmpeg, modèle auto.
- **Glisser-déposer**, raccourci `Ctrl+Entrée`, squelettes, toasts,
  `prefers-reduced-motion` respecté.

Hook d'automatisation : `window.clipagent.{start,watch,openJob,renderResults}`.

### Robustesse du backend

| Protection | Détail |
|---|---|
| **Validation préalable** | source/URL/durée/disque (< 2 Go) → HTTP **422** avec le motif exact |
| **Concurrence bornée** | 2 tâches navigateur simultanées (`Semaphore`) |
| **Retries de capture** | coupure réseau retentée 2× avec relance de la lecture |
| **Annulation** | `DELETE /api/jobs/{id}` interrompt la tâche au prochain point de progression |
| **Rétention** | `purge(keep=20)` supprime les tâches terminées les plus anciennes |
| **Persistance des tâches** | `output/.jobs/<id>.json`, rechargées au démarrage |
| **Cache de transcription** | empreinte SHA-1 du média → le SRT est réutilisé |
| **Mesures par phase** | durées téléchargement / transcription / analyse / rendu |

### Couche de service

`clipagent/service.py` factorise les opérations (`analyze`, `render`,
`transcribe_media`, `download_video`) avec un **rappel de progression**
`on_progress(message, ratio)` : le CLI, l'API et les tests utilisent le même code.

```python
from clipagent.service import ClipRequest, analyze

result = analyze(
    ClipRequest(url="https://kick.com/…/videos/…", style="streamer", num_clips=6),
    on_progress=lambda msg, ratio: print(f"{ratio:5.0%} {msg}"),
)
```

---

## 🎮 Boîte à outils GTA 6 et formats de Shorts

Un second atelier, orienté **contenu gaming** : il prend une VOD de stream (ou
une fenêtre déjà téléchargée), trouve les moments, et rend des clips verticaux
habillés « Vice City » — avec ou sans le visage du streamer.

```powershell
.\.venv\Scripts\python.exe scripts\gta6.py setup     # ffmpeg, yt-dlp, Whisper, espace de travail
.\.venv\Scripts\python.exe scripts\gta6.py doctor    # diagnostic de l'environnement
.\.venv\Scripts\python.exe scripts\gta6.py trends --hours 24
.\.venv\Scripts\python.exe scripts\gta6.py run "<url>" --clips 3 --style gta6 --cta "Follow for more GTA 6"
.\.venv\Scripts\python.exe scripts\gta6.py style output\gta6\jobs\<id> --pick 1 --hook "He walked into gator water"
.\.venv\Scripts\python.exe scripts\gta6.py check output\gta6\jobs\<id>\edits\clip_1_gta6.mp4
```

**Le style GTA 6** : pastille `GTA 6` animée, accroche blanche à contour noir et
ombre rose, sous-titres **karaoké** (mot actif rose `#FF2E88`), étalonnage (+10 %
saturation, +5 % contraste, vignettage), CTA de fin. Trois cadrages :

| `--layout` | Image | Quand |
|---|---|---|
| `fill` | jeu plein cadre 9:16 | action centrée |
| `blur` | 16:9 entier sur fond flou | plans larges, dialogue |
| `facecam` | **caméra du streamer en haut** (1080×608) + jeu dessous | le visage doit être dans le clip |

```powershell
# visage du streamer détecté automatiquement (OpenCV / YuNet)
.\.venv\Scripts\python.exe scripts\gta6.py style output\gta6\jobs\<id> --pick 1 `
  --layout facecam --hook "He stole a car at gunpoint" --cta "Follow for more GTA 6"

# transcription illisible : pas de sous-titres plutôt que du bruit
… --layout facecam --captions none
```

`--cam auto` détecte le visage puis élargit la boîte de 15 % vers le haut ;
`--cam x:y:w:h` la force. `--trim-bottom 0.17` retire les sous-titres déjà
incrustés dans une rediffusion. Rien n'est publié automatiquement : chaque clip
sort avec un **crédit du créateur** et une légende prête à publier.

### Shorts scriptés (voix off + texte plein cadre)

Calqué sur `youtube.com/shorts/uz-Iq7nCfnA` : voix off continue, plans de 1 à
3 s, un texte plein cadre par phrase, CTA final. **La voix commande le montage** :
chaque phrase est synthétisée d'abord (`scripts/tts.ps1`, System.Speech, hors
ligne), sa durée réelle devient celle du plan — aucune désynchronisation possible.

```powershell
.\.venv\Scripts\python.exe scripts\gta6_short.py --spec output\gta6\shorts\<spec>.json --out output\gta6\shorts\<nom>.mp4
```

### Édit paroles façon TikTok (`lyric_edit.py`)

Un **mot de la chanson par écran**, géant et rose (`#FFB6D5`, Arial Black), sur
des plans cinématiques, qui change sur l'attaque du mot chanté. La voix commande
le texte : `plan_words`, `fit_size` mesurent l'encre réelle par lettre.

```powershell
.\.venv\Scripts\python.exe scripts\lyric_edit.py --spec <spec>.json --out <nom>.mp4 --work <dossier_travail>
```

### Short hype sur le beat (`hype_edit.py` + `hype_beats.py`)

Pas de voix off : **la musique commande**. Une coupe sur le beat (`cut_every`),
un punch-in de zoom et un flash blanc sur chaque coupe, des textes jaunes qui
claquent, une accroche en haut. `hype_beats.py` mesure le BPM et la phase (flux
spectral + autocorrélation, numpy seul).

```powershell
.\.venv\Scripts\python.exe scripts\hype_beats.py <source> --start 62.05 --duration 12 --json
.\.venv\Scripts\python.exe scripts\hype_edit.py --spec <spec>.json --out <nom>.mp4 --work <dossier_travail>
```

### Short « histoire » (`story_short.py`)

Court métrage illustré calqué sur `youtube.com/shorts/zlslOG99XNA` : voix off
edge-tts (`en-US-AndrewNeural`), **une image par phrase**, sous-titres **mot à
mot** (Montserrat ExtraBold, `fontsdir`), coupe à chaque groupe de 1-3 mots,
recadrage large/serré alterné sur la même image.

```powershell
.\.venv\Scripts\python.exe scripts\story_short.py --spec <spec>.json --out <nom>.mp4 --ffmpeg <ffmpeg>
```

### Trouver une source

```powershell
.\.venv\Scripts\python.exe scripts\yt_search.py "gta 6 stream" --limit 10
.\.venv\Scripts\python.exe scripts\yt_probe.py "https://www.youtube.com/watch?v=<id>"
.\.venv\Scripts\python.exe scripts\yt_window.py <video> --from 4h30 --to 4h50
.\.venv\Scripts\python.exe scripts\audio_energy.py output\gta6\sources
```

`yt_probe.py` liste les formats disponibles avant de télécharger ;
`audio_energy.py` classe les fenêtres par énergie sonore pour repérer l'action
sans regarder des heures de VOD.

---

## 📈 Automatisation YouTube (SEO 2026, prime-time US)

Scripts pour piloter la chaîne `@dreamplay_gaming` : audit des performances et
du SEO, veille virale, production de Shorts et publication planifiée aux heures
prime-time américaines (`12:00` et `19:00` `America/New_York`).

```powershell
# Audit de la chaîne + audit SEO (scores, tags, catégorie, langue)
python scripts/yt_manager.py status
python scripts/yt_manager.py audit
python scripts/yt_manager.py seo-audit
python scripts/yt_manager.py update-seo --dry-run     # puis sans --dry-run pour appliquer

# Veille virale et production de Shorts 9:16
python scripts/yt_manager.py discover --hours 72 --limit 12
python scripts/yt_manager.py produce --auto --clips 3 --layout blur

# File d'attente OAuth et créneaux US
python scripts/yt_upload.py auth
python scripts/yt_upload.py status
python scripts/yt_upload.py upload-next --dry-run
python scripts/yt_manager.py publish-slot --limit 2 --hours 12 19 --location "New York, NY"
```

Règles SEO intégrées : titres ≤ 60 caractères avec `#Shorts`, description
naturelle + crédit créateur + CTA + 2–5 hashtags, 3–12 tags pertinents,
`categoryId: 20` (Gaming), `en`/`en`, `processed_sources.json` et
`upload_queue.json` pour éviter les doublons et les doubles publications.
Détails : `.agents/skills/youtube-senior-manager/SKILL.md`.

---

## Tests et CI

```powershell
.\.venv\Scripts\python.exe -m pytest      # 402 tests
```

La suite couvre le parsing SRT/VTT, la validation des clips, le découpage
narratif, la construction des commandes FFmpeg, l'orchestration du pipeline,
l'API web, les styles et hooks, la boîte à outils GTA 6 (styles, cadrages,
montage scripté, paroles, hype, histoire) et l'automatisation YouTube — **aucun
appel réseau, aucun binaire externe requis**.

La CI GitHub Actions (`.github/workflows/ci.yml`) exécute :

1. `pytest` sur Python 3.11 et 3.13 ;
2. `pyflakes` sur tous les fichiers Python suivis ;
3. la construction du paquet (`sdist` + `wheel`) ;
4. un **rendu ffmpeg de bout en bout** (source synthétique → clip 9:16).

Le workflow `release.yml` construit et publie automatiquement les artefacts sur
chaque tag `v*.*.*`.

---

## Structure du projet

```
clipagent/
├── cli.py             # parseur d'arguments + dispatch
├── commands.py        # implémentation des commandes
├── service.py         # couche de service (CLI + API), callbacks de progression
├── config.py          # réglages (env + CLI)
├── models.py          # Segment / ClipProposal / Clip
├── transcript.py      # lecture SRT/VTT, fenêtrage, export
├── selection.py       # validation pure (bornes, durées, doublons, heuristique)
├── narrative.py       # découpage narratif TextTiling (d'après ClipsAI)
├── scoring.py         # classement des fenêtres (mouvement + chat)
├── chat.py            # chat replay Kick (extraction, densité, contexte)
├── refinement.py      # affinage pur des hooks et moments forts (bornes, pic, chevauchement)
├── llm.py             # agent OpenAI Agents SDK + outils (sélection + affinage)
├── model_picker.py    # sélection automatique du modèle (sonde + classement)
├── browser.py         # pilotage Chromium (storyboard, capture, retries)
├── browser_pipeline.py# orchestration du mode navigateur
├── editing.py         # plan de montage pur (silences, caméras, punch-ins, sous-titres)
├── ffmpeg.py          # commandes de rendu (coupe, montage multi-plans, face cam, ASS)
├── facecam.py         # détection du visage (OpenCV YuNet, médiane, panneau webcam)
├── subtitles.py       # génération ASS (2 styles, 2 référentiels, recalage montage)
├── hooks.py           # accroche TikTok (nettoyage, scoring, mot d'accent)
├── styles.py          # styles visuels (tiktok, gaming, punch, streamer, arabic…)
├── pipeline.py        # orchestration + rapport
├── api/               # FastAPI (jobs, SSE, téléchargements)
├── web/               # interface web (HTML/CSS/JS vanilla)
└── data/              # modèles YuNet + cascade Haar

scripts/               # GTA 6, shorts scriptés, paroles, hype, histoire, YouTube
docs/                  # analyses, guides, styles, sources
tests/                 # 402 tests pytest (sans réseau)
integrations/          # copies datées MIT : clipsai, gtavi-claudecode
examples/              # transcriptions SRT d'exemple
```

---

## Documentation

| Fichier | Contenu |
|---|---|
| [`GUIDE_ETAPES.md`](GUIDE_ETAPES.md) | guide pas à pas (navigateur, livestream, classique) |
| [`AGENTS.md`](AGENTS.md) | conventions d'architecture pour les agents de code |
| [`docs/agent-version-finale.md`](docs/agent-version-finale.md) | référence finale de l'agent |
| [`docs/gtavi-claudecode-analyse.md`](docs/gtavi-claudecode-analyse.md) | analyse de l'intégration amont (MIT) |
| [`docs/clipsai-analyse.md`](docs/clipsai-analyse.md) | ce qui est repris de ClipsAI (TextTiling) |
| [`docs/gta6-style.md`](docs/gta6-style.md) | anatomie du style, cadrages, pièges |
| [`docs/gta6-shorts.md`](docs/gta6-shorts.md) | format « Viceprint », moteur de montage scripté |
| [`docs/sources-gta6.md`](docs/sources-gta6.md) | chaînes vérifiées, procédure de sondage |
| [`CHANGELOG.md`](CHANGELOG.md) | historique des versions |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | contribuer, tests, conventions |
| [`SECURITY.md`](SECURITY.md) | politique de sécurité |
| [`README.en.md`](README.en.md) | English overview |

---

## FAQ

**clipagent est-il gratuit et open source ?**
Oui, sous licence MIT. Vous pouvez l'utiliser, le modifier et le redistribuer.

**Faut-il une clé API OpenAI ?**
Non. Sans clé, la sélection passe en mode narratif (TextTiling) puis
heuristique. Une clé (OpenAI, NVIDIA NIM, Ollama local, etc.) améliore les
titres, accroches et choix des extraits.

**Est-ce que ma VOD est téléchargée ?**
Pas en mode navigateur : seule l'audio des fenêtres candidates et la vidéo des
extraits retenus sont capturés (quelques dizaines de Mo). Le parcours livestream
utilise yt-dlp, avec options `--audio-only` et `--sections`.

**Quels formats de sortie sont supportés ?**
Extraits verticaux 9:16 (1080×1920 par défaut), également 16:9 ou 1:1 via
`--aspect`, en MP4 H.264/AAC avec sous-titres incrustés (libass).

**Puis-je l'utiliser avec un modèle local ?**
Oui : Ollama (`http://localhost:11434/v1`), vLLM ou tout endpoint compatible
OpenAI. La transcription Whisper est déjà 100 % locale.

**Les clips sont-ils publiés automatiquement ?**
Non. Les scripts YouTube préparent la file d'attente et les créneaux, mais
aucune publication n'a lieu sans commande explicite (`upload-next`, `publish-slot`).

**Quels navigateurs sont nécessaires ?**
Edge ou Chrome (Playwright) : le Chromium embarqué n'a pas les codecs H.264
utilisés par Kick. Le projet détecte `msedge` puis `chrome`.

---

## Contribuer

Les contributions sont bienvenues ! Lisez [`CONTRIBUTING.md`](CONTRIBUTING.md)
et le [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md). Ouvrez une issue via les
gabarits ou proposez directement une pull request.

## Sécurité

Merci de ne pas ouvrir d'issue publique pour une faille : voir
[`SECURITY.md`](SECURITY.md). Ne committez jamais `.env`, jetons OAuth ou
médias lourds.

## Licence et citation

Distribué sous licence **MIT** — voir [`LICENSE`](LICENSE).

© 2026 Oussama Kaddech. Les intégrations amont (`integrations/clipsai`,
`integrations/gtavi`) conservent leurs licences MIT respectives.

Si vous citez ce projet, utilisez le fichier [`CITATION.cff`](CITATION.cff) ou :

```bibtex
@software{clipagent2026,
  author  = {Kaddech, Oussama},
  title   = {clipagent — AI Video Clipping Agent},
  year    = {2026},
  url     = {https://github.com/oussamakaddech/video-clip-agent},
  version = {0.1.0},
  license = {MIT}
}
```

<p align="center">
  ⭐ Si clipagent vous aide à produire vos Shorts, laissez une étoile au dépôt !
</p>

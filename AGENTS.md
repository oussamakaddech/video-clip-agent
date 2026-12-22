# AGENTS.md — video-clip-agent

## Projet
Agent IA de **clipping vidéo** : à partir d'une VOD longue (Kick, YouTube…) et de
sa transcription, il sélectionne les moments forts, puis rend des extraits
**verticaux 9:16 sous-titrés**, avec accroche TikTok et **face cam** (visage du
streamer détecté et superposé en bas).

Projet **autonome**, hors dépôt `pfe-d2f-enseignants`. Python 3.10+.

## Deux modes de collecte
| Mode | Commande | Réseau | Usage |
|---|---|---|---|
| **Navigateur** (recommandé) | `clipagent browse --url <vOD>` | quelques dizaines de Mo | VOD de plusieurs heures, connexion faible |
| Fichier local | `clipagent run --video v.mp4 --transcript v.srt` | local | vidéo courte |

Le mode navigateur lit la VOD **dans Edge/Chrome** (Playwright) : storyboard
(1 image / N s), captures ciblées, transcription Whisper **en local**. La VOD
complète n'est jamais téléchargée.

> Edge ou Chrome est **obligatoire** : le Chromium de Playwright n'a pas les
> codecs H.264 (Kick sert en HLS/H.264).

## Architecture (règles structurantes)
1. **Le LLM ne fait que proposer.** Toute validation (bornes, durées, doublons,
   recouvrement, ancrage hook, diversité) vit dans `clipagent/selection.py` —
   logique **pure**, sans dépendance ni réseau, **couverte par des tests**.
2. **Outils `ffmpeg.py` = construction de commandes séparée de l'exécution**
   (`build_*` vs `render_*`) → testables sans binaire externe.
3. **Import du SDK OpenAI différé** (`agents`, `imageio_ffmpeg`, `faster_whisper`,
   `cv2`) : la suite de tests doit passer même sans ces dépendances.
4. **Repli sans clé API** : `narrative_proposals` (puis `heuristic_proposals`
   si la transcription est trop courte). Le pipeline ne doit jamais échouer à
   cause du LLM (warning + repli), jamais perdre l'utilisateur.
5. **Deux référentiels de temps** dans l'ASS : `absolute=True` (source complète,
   seek de sortie) et `absolute=False` (fragment téléchargé, temps relatifs au
   fragment). Ne jamais mélanger.
6. **Les webm de MediaRecorder** déclarent une résolution d'en-tête parfois
   fausse (284x160 pour des frames 1280x720) : **normaliser la taille avant
   tout `crop`**, sinon ffmpeg refuse.
7. **Le plan de montage est pur** (`clipagent/editing.py`) : silences coupés
   (`Timeline`), plans caméra (`Shot`), morceaux rendus (`pieces`) et
   `needs_edit` sont calculés sans ffmpeg ni réseau, puis testés. Le rendu
   legacy d'un plan unique reste **identique** quand `needs_edit` est faux.
8. **Trois référentiels de temps** : source absolue, fragment (`offset`), et
   **sortie du montage** (`edit_plan.timeline.map_time`). Les sous-titres d'un
   montage sont écrits dans le référentiel de sortie et repositionnés par plan
   (`edit_plan.layout_at(t, output=True)`).
9. **L'affinage ne fait que proposer** (`clipagent/refinement.py`) : bornes
   calées sur les phrases, durées, dérive par rapport à l'extrait d'origine,
   chevauchement entre extraits, pic dans les bornes et hook nettoyé sont
   validés sans réseau ni ffmpeg. Sans clé/panne, les extraits restent tels
   quels + avertissement ; le rendu legacy reste inchangé.

## Modules
| Fichier | Rôle | Lignes |
|---|---|---|
| `cli.py` | parseur d'arguments + dispatch | ~180 |
| `commands.py` | implémentation des 9 commandes | ~430 |
| `service.py` | **couche de service** (CLI + API), avec callbacks de progression | ~330 |
| `api/server.py` | API FastAPI (jobs, SSE, téléchargements) + interface web | ~290 |
| `api/jobs.py` | file de tâches (threads, concurrence bornée, annulation) | ~170 |
| `api/schemas.py` | modèles de requête/réponse (validation pydantic) | ~70 |
| `web/` | interface web (HTML/CSS/JS vanilla, sans dépendance) | 3 fichiers |
| `browser.py` | pilotage Chromium (storyboard, capture, retries) | ~420 |
| `browser_pipeline.py` | orchestration du mode navigateur | ~480 |
| `scoring.py` | classement des fenêtres (mouvement + chat) | ~140 |
| `chat.py` | chat replay Kick (extraction, densité, contexte) | ~190 |
| `selection.py` | **validation pure** des extraits | ~430 |
| `refinement.py` | **affinage pur** des hooks et moments forts (bornes, pic, chevauchement) | ~280 |
| `narrative.py` | **découpage narratif** TextTiling (d'après ClipsAI) | ~380 |
| `editing.py` | **plan de montage pur** (silences, caméras, punch-ins, morceaux) | ~645 |
| `ffmpeg.py` | commandes de rendu (coupe, montage multi-plans, face cam, ASS) | ~1160 |
| `facecam.py` | détection du visage (OpenCV YuNet, médiane, panneau webcam) | ~540 |
| `pipeline.py` | pipeline local (plan → rendu → rapport) | ~580 |
| `llm.py` | agent OpenAI Agents SDK + outils | ~470 |
| `styles.py` | styles visuels (tiktok, gaming, punch, streamer, arabic…) | ~555 |
| `hooks.py` | accroche TikTok (nettoyage, scoring, mot d'accent) | ~225 |
| `subtitles.py` | génération ASS (2 styles, 2 référentiels, recalage montage) | ~410 |
| `model_picker.py` | **sélection automatique du modèle** (sonde + classement) | ~260 |
| `service.py` | couche de service (CLI + API), comparaison de styles | ~430 |

## Intégration GTA 6 (`integrations/gtavi/`)
Copie datée du plugin MIT **gtavi-claudecode** (commit `dd95d39`) : 14 scripts
(découverte, scoring de moments, rendu 1080x1920, face cam, contrôle avant
publication) + 16 fiches `SKILL.md` qui sont des **consignes d'agent**, pas du
code. Analyse complète : `docs/gtavi-claudecode-analyse.md`.

- Toujours passer par le pont `scripts/gta6.py` : il met `ffmpeg` dans le `PATH`
  (`output/gta6/bin`) et fixe `CLIP_DESK_HOME` (`output/gta6`). Lancer un script
  amont directement échoue.
- Deux fonctions seulement sont patchées dans `common.py` (`tool`, `ffprobe`) ;
  le pont `scripts/compat.py` fournit `ffprobe` via PyAV (absent du poste).
- `scripts/gta6.py run` ajoute : accroches heuristiques (sans LLM), légendes avec
  crédit, rapport `report.md`/`report.json`. Rien n'est publié automatiquement.
- Trouver une source (chaînes vérifiées, fenêtre à télécharger, contrôle des
  sous-titres incrustés) : `docs/sources-gta6.md` + `scripts/yt_search.py`,
  `scripts/yt_window.py`, `scripts/audio_energy.py`.
- Trois cadrages : `fill` (jeu plein cadre), `blur` (16:9 sur fond flou) et
  `facecam` (caméra du streamer en haut 1080x608, jeu dessous). La boîte caméra
  vient de la détection YuNet de l'upstream (`--cam auto`) ou de `--cam x:y:w:h`.

## Intégration ClipsAI (`integrations/clipsai/`)
Copie datée du dépôt MIT **clipsai** (commit `8e73c8a`, v0.2.1) : référence
seulement, **le code amont ne tourne pas ici** (`whisperx` + `torch` +
`sentence-transformers` + `pyannote` ≈ 3 Go, jeton Hugging Face). Analyse :
`docs/clipsai-analyse.md`.

- Ce qui est repris est **l'algorithme** : `clipagent/narrative.py` réimplémente
  le TextTiling (frontières de sujet) et la fusion hiérarchique de `ClipFinder`
  sur des vecteurs lexicaux, sans aucune dépendance.
- Deux écarts assumés : la **pause** entre deux phrases entre dans le score de
  cohésion (des vecteurs lexicaux disjoints donnent sinon 0 partout, donc
  aucune frontière), et une **cascade de seuils** (`high` → `average` → `low`)
  évite de fusionner toute la vidéo en un seul extrait.
- Sélection : `--selection auto|llm|narrative|heuristic` (`CLIPAGENT_SELECTION`).
  `auto` = LLM si clé API, sinon narratif, sinon heuristique.

## Affinage IA des hooks et moments forts (`clipagent/refinement.py`)
Après une sélection LLM réussie (`plan.mode == "llm"` ou `"browser+llm"`), un
second agent (`Highlight Refiner`) précise les bornes du moment fort, le pic
(vignette), le hook, le titre, la raison et le score. Options :
`--refine/--no-refine`, `CLIPAGENT_REFINE`, `Settings.refine`, API/web ; la
commande `clipagent refine --plan … --transcript …` affine un plan existant
(`force=True`, exige une clé API). Sans clé ou en cas de panne : extraits
conservés + avertissement.

- `apply_refinements` ne mute pas les extraits : durée `min_clip`/`max_clip`,
  calage phrases, dérive (≥ 50 % de l'extrait d'origine conservé), chevauchement
  ≥ 35 % rejeté, pic dans les bornes, hook nettoyé/tronqué au style.
- `Clip.peak` et `Plan.refined` sont sérialisés dans le plan JSON et relus par
  `plan_from_json` / l'API ; la vignette est prise au pic s'il existe.
- 22 tests dans `tests/test_refinement.py`.

## Montage dynamique (`clipagent/editing.py`)
Un extrait moderne n'est plus un plan unique : `build_edit_plan` croise la
transcription et le style pour produire un `EditPlan` (plans + timeline +
morceaux). Les styles `gaming`, `punch`, `tiktok`, `hype`, `hormozi`, `neon`,
`reels` et `streamer` activent `camera_mode="auto"` ; `gaming`, `punch`,
`tiktok`, `reels`, `hype` et `hormozi` activent aussi `tighten_silences`.

- **Silences** (`plan_silence_cuts`) : blancs > 0,85 s réduits à ~0,3 s (tête et
  queue comprises) ; la parole n'est jamais coupée (`Timeline.ranges` la couvre
  intégralement). Un transcript relatif au fragment utilise `origin=offset`.
- **Caméras** (`plan_camera_shots`) : `auto` ouvre sur `cam-bottom` pendant
  l'accroche si le visage est détecté, puis alterne `full` (punch-in ou non),
  `cam-bottom` et `pip`, avec coupes recalées sur les débuts de phrase (repli
  sur le début le plus proche à ±0,8 s pour ne pas couper au milieu d'un mot) ;
  `dynamic` resserre le rythme ; `off` force `full` ; `facecam` garde le layout
  caméra ; `static` garde un plan unique (chemin historique).
- **Quantification image** (`quantize_timeline`, `quantize_shots`,
  `build_edit_plan(fps=…)`) : toutes les bornes (plans, plages, morceaux) sont
  alignées sur la grille `fps`, en arrondissant les plages vers l'extérieur
  pour ne pas couper un mot. Chaque morceau rendu a un nombre entier d'images
  et une durée audio identique (`trim=end_frame`, `atrim`) : pas de dérive
  son/image ni de sous-titres sur les montages longs. `pipeline.build_clip_edit_plan`
  passe `settings.fps`.
- **Rendu** (`ffmpeg.build_edit_command`) : un input par morceau avec
  `-ss` (fichier local) ou `trim`/`atrim` (fragment webm, `seek="filter"`),
  concat video+audio, puis filtres globaux (étalonnage, vignette, ASS, logo,
  loudnorm). Le legacy `build_cut_command` reste utilisé quand
  `edit_plan.needs_edit` est faux. En seek d'entrée, `-t` prend une image de
  marge et le filtre `trim=end_frame` coupe exactement le nombre d'images
  voulu (les arrondis de timestamp ffmpeg ne suffisent pas).
- **Sous-titres** : `write_clip_ass(edit_plan=…)` recale les segments sur la
  sortie et pose `\an2\pos(540, Y)` par plan (`subtitle_margin_for_layout`) :
  marge basse du bandeau pour `cam-bottom`/`split`/`blur`, marge PiP pour un
  cercle en coin, marge pleine pour `full`. En karaoké, le mot surligné
  restaure la couleur de base et l'échelle (`\c…&\fscx100\fscy100`), jamais
  `\r` qui remettrait aussi la position du style.
- **Hook** : `hook_emphasis` colore le mot le plus fort (≥ 3 mots seulement) avec
  `hook_accent_color` ; `strongest_word_index` privilégie chiffres puis mots
  forts, et le dernier à égalité.
- **Face cam** : échantillonnage **dans l'extrait** (`start=clip.start` ou
  `offset`), agrégation **médiane** (`aggregate_face_boxes`) et détection de
  panneau dans les quatre coins (`webcam_corner`, haut compris).
- **Réglages** : `--camera-mode`, `--tighten-silences/--no-tighten-silences`,
  `CLIPAGENT_CAMERA_MODE`, `CLIPAGENT_TIGHTEN_SILENCES`, `camera_mode` et
  `tighten_silences` dans `ClipRequest` / `ClipJobRequest` / interface web.
  `clip.edit` (résumé sérialisable) est enregistré dans le plan JSON.

## Shorts scriptés (`scripts/gta6_short.py`)
Le short de référence `youtube.com/shorts/uz-Iq7nCfnA` (Viceprint, 57 s, 11,8 M
de vues) n'est **pas un extrait de VOD** : c'est un montage scripté — voix off
continue, plans de 1 à 3 s, un texte plein cadre par phrase, CTA final. Reproduit
par `scripts/gta6_short.py` (spec JSON) + `scripts/tts.ps1` (System.Speech, hors
ligne). Analyse et mode d'emploi : `docs/gta6-shorts.md`.

- **La voix commande le montage** : chaque phrase est synthétisée d'abord, sa
  durée réelle devient celle du plan (+ 0,22 s). Le texte et l'image ne peuvent
  pas se désynchroniser.
- `plan_shots` / `build_ass` / `build_command` sont purs et testés
  (`tests/test_gta6_short.py`) : aucun binaire, aucune synthèse en test.
- Le crédit est placé **sous** le logo du streamer (y=262), sinon les deux se
  superposent.
- Champ `focus` (0 → 1, défaut 0,5) : décale la fenêtre 9:16 pour un sujet qui
  n'est pas au centre de la source 16:9. À régler sur une image du plan — un
  `focus` trop serré coupe le sujet, un `focus` trop large tranche les infobulles
  du jeu en plein mot.

## Édit paroles (`scripts/lyric_edit.py`)
Le TikTok `tiktok.com/@travitoeditz3500/video/7711093492600114464` n'est pas un
short scripté non plus : un **mot de la chanson par écran**, géant et rose
(#FFB6D5, 88 % d'opacité, Arial Black), sur des plans cinématiques, qui change
sur l'attaque du mot chanté. Reproduit par `scripts/lyric_edit.py` (spec JSON).
Trois clips livrés : `output/gta6/shorts/lyrics-travisscott-v{1,2,3}.mp4`
(couplet 1, couplet 2, refrain).

- **La voix commande le texte** : un mot reste affiché jusqu'au début du suivant
  (`plan_words`). Un mot tenu 2 s reste 2 s — changer le plan à ce moment-là.
- `fit_size` dimensionne le mot sur la table `WIDTHS` (encre mesurée par lettre
  + interlettre 0,069 em), pas sur une moyenne. L'apostrophe y est (0,190 em).
- `plan_shots` / `build_ass` / `build_command` sont purs et testés
  (`tests/test_lyric_edit.py`).
- `"fade_in": 0` : la première image est pleine. Un fondu d'entrée rend la
  vignette TikTok noire (c'est la première frame).
- `bars` (fraction de hauteur) retire le letterbox **avant** le crop 9:16.
- La chanson et les images des trailers ne sont pas libres : voir
  `output/gta6/shorts/README.md`, section « Droits ».

## Short hype (`scripts/hype_edit.py`)
Troisième format : **pas de voix off**, c'est la musique qui commande. Une coupe
sur le beat (`cut_every`), un punch-in de zoom et un flash blanc sur chaque
coupe, des textes jaunes qui claquent, une accroche en haut. `hype_beats.py`
mesure le BPM et la phase (flux spectral + autocorrélation, numpy seul). Un clip
livré : `output/gta6/shorts/hype-vice-city.mp4` (12 s, 12 coupes).

- **Coupes quantifiées à l'image** (`trim=end_frame`, `setpts=PTS-STARTPTS`) :
  un `-t 1,0037` donne 30 ou 31 images, la grille dérive de plusieurs images sur
  12 plans et chaque plan montre la fin du précédent.
- `plan_cuts` / `build_ass` / `build_command` sont purs et testés
  (`tests/test_hype_edit.py`) ; `tests/test_hype_beats.py` teste le tempo sur
  une piste de clics synthétique.
- Pas de flash sur la première coupe : la première image doit rester l'image.
  Le texte, lui, est visible dès la frame 0 (pas de fondu d'entrée).
- Les trailers coupent parfois toutes les 0,6 s : une fenêtre de 1 s doit être
  vérifiée sur trois images (début, milieu, fin), pas sur une planche `fps=1`.
- `bars` avant le crop 9:16, comme pour l'édit paroles.

## Short « histoire » (`scripts/story_short.py`)
Quatrième format, calqué sur `youtube.com/shorts/zlslOG99XNA` (« Why They Put
Tires on a Train », 73 s) : court métrage illustré — voix off edge-tts
(`en-US-AndrewNeural`), **une image par phrase**, sous-titres **mot à mot**
(Montserrat ExtraBold 108, `output/story/fonts/`, `fontsdir`), coupe à chaque
groupe de 1-3 mots, recadrage large/serré alterné sur la même image.
- La voix commande le montage : `WordBoundary` d'edge-tts → mots → groupes
  (`bind_punctuation` rattache la ponctuation d'origine, sinon un sous-titre
  enjambe « permission So ») → plans quantifiés à l'image.
- `plan_shots`, `group_words`, `build_ass`, `build_scene_command`,
  `build_voice_command`, `build_final_command` sont purs et testés
  (`tests/test_story_short.py`).
- Images : Pollinations (sans clé, `output/story/work/fetch_images.py`) plafonne
  à **576×1024** et 1 image / 45 s ; prompt **court** obligatoire (préfixe
  « 3D cartoon animation style: » + scène + formule « cute flat-shaded
  characters with bold black outlines… »), sinon figurine de studio ou rendu
  réaliste. Détail et spec : `output/story/PROMPT.md`.
- Rendu : `output/story/clips/secret-subway-v1.mp4` (brouillon), notice
  `output/story/clips/README.md`. Commande : `python scripts/story_short.py
  --spec <json> --out <mp4> --ffmpeg <ffmpeg>`.

## Commandes
```powershell
.\.venv\Scripts\python.exe -m pytest                      # 402 tests
.\.venv\Scripts\python.exe -m clipagent refine --plan output\clips_plan.json --transcript v.srt --style tiktok
.\.venv\Scripts\python.exe -m clipagent doctor            # diagnostic env
.\.venv\Scripts\python.exe -m clipagent plan --transcript v.srt --selection narrative --min-clip 25 --max-clip 60
.\.venv\Scripts\python.exe -m clipagent browse --url <vOD> --style gaming --camera-mode auto --tighten-silences
.\.venv\Scripts\python.exe -m clipagent run --video v.mp4 --transcript v.srt --style punch --camera-mode dynamic
.\.venv\Scripts\python.exe -m clipagent finalize --plan output\clips_plan.json --fragments output\work
.\.venv\Scripts\python.exe scripts\gta6.py setup           # ffmpeg/yt-dlp/whisper + espace de travail
.\.venv\Scripts\python.exe scripts\gta6.py trends --hours 24
.\.venv\Scripts\python.exe scripts\gta6.py run "<url>" --clips 3 --max-minutes 25 --layout fill
.\.venv\Scripts\python.exe scripts\gta6.py style output\gta6\jobs\<id> --pick 3 --hook "He walked into gator water" --cta "Follow for more GTA 6"
.\.venv\Scripts\python.exe scripts\gta6_short.py --spec output\gta6\shorts\<spec>.json --out output\gta6\shorts\<nom>.mp4
.\.venv\Scripts\python.exe scripts\lyric_edit.py --spec output\gta6\shorts\<spec>.json --out output\gta6\shorts\<nom>.mp4 --work output\gta6\shorts\_work_<nom>
.\.venv\Scripts\python.exe scripts\hype_beats.py output\gta6\sources\trailers\full.webm --start 62.05 --duration 12 --json
.\.venv\Scripts\python.exe scripts\hype_edit.py --spec output\gta6\shorts\<spec>.json --out output\gta6\shorts\<nom>.mp4 --work output\gta6\shorts\_work_<nom>
```

## Environnement
- venv local `.venv` (Python 3.13 système : `C:\Users\oussama\AppData\Local\Programs\Python\Python313\python.exe`).
- `ffmpeg` absent du système → repli automatique sur `imageio-ffmpeg`
  (binaire embarqué **avec libass** → filtre `subtitles` disponible).
- `playwright==1.49.1` (épinglé : correspond au Chromium 1148 déjà présent).
- OpenCV 5 : plus de cascades Haar → **YuNet** (`clipagent/data/face_detection_yunet_2023mar.onnx`, 232 Ko).
- `av<16` requis par faster-whisper (PyAV 19 casse `metadata_errors`).
- CUDA absent sur ce poste → repli CPU automatique (détection `cublas`).

## Pièges déjà payés
- `run_sync()` de l'API Agents refuse une boucle asyncio active (Playwright) →
  l'appel LLM est déporté dans un thread (`llm._run_agent_sync`).
- Le tracing du SDK vise l'API OpenAI → `OPENAI_AGENTS_DISABLE_TRACING=1` avec un
  endpoint tiers.
- Les modèles « raisonneurs » (Nemotron) **consomment tous les tokens en
  réflexion** avant d'appeler un outil : budget ≤ 300 tokens ⇒ faux négatif.
  Sondage : `max_tokens=1024` + `enable_thinking: false` (NVIDIA).
- Les webm n'ont pas de durée lisible (`Duration: N/A`) → échantillonner le
  début du fragment, ne pas lire la durée.
- Une frame d'extraction périmée fausse la détection de visage → supprimer le
  fichier **avant** extraction.
- Un montage rendu depuis un **fragment webm** utilise `trim`/`atrim` dans le
  filtre (`seek="filter"`), pas `-ss` par morceau : les webm MediaRecorder n'ont
  pas de durée lisible et le seek d'entrée dérive.
- Les sous-titres d'un montage **ne doivent pas** garder les temps source : ils
  sont recalés sur `Timeline.map_time` et positionnés par plan, sinon ils
  s'affichent pendant un silence coupé ou sous la bande caméra.
- Les images d'accroche d'un édit ont un `\fad` d'entrée : la couleur d'accent
  doit être **restaurée** après le mot accentué (`\c&H00FFFFFF&`), sinon la fin
  du hook passe entièrement en couleur.
- Les avertissements d'un plan JSON ne doivent pas être rejoués au run suivant.
- `Set-Content -Encoding UTF8` (PowerShell) écrit un BOM → lire en `utf-8-sig`.
- Les fichiers `/static` doivent être servis **sans cache** (le navigateur
  garde une version périmée du front).
- Les tâches vivent **en mémoire** : un redémarrage du serveur les perd.
- `imageio-ffmpeg` ne fournit **que ffmpeg** (pas ffprobe), et yt-dlp exige un
  exécutable nommé `ffmpeg.exe` dans le `PATH` (sinon il refuse
  `--download-sections` et le muxing) → le pont `scripts/gta6.py` crée
  `output/gta6/bin/ffmpeg.exe` (lien dur) et fournit `ffprobe` via PyAV.
- Les scripts amont de `integrations/gtavi/` appellent `sys.exit()` au premier
  échec : les lancer en **sous-processus**, sinon une erreur réseau tue
  l'orchestrateur au milieu du pipeline.
- La parole se chevauche parfois dans une transcription : deux groupes de
  sous-titres au même point d'ancrage s'impriment l'un sur l'autre
  (`THAT'SGOINGTO`) → borner chaque groupe au début du suivant
  (`scripts/gta6_style.py`).
- Les rediffusions YouTube portent souvent leurs **propres sous-titres incrustés**
  en bas du cadre : `--trim-bottom` (style GTA 6) les retire avant le cadrage,
  sinon ils se superposent aux nôtres. Attention, trimer **remonte** le reste du
  cadre : `trim = 1 - (haut de la bande de texte)`. Sur la VOD Speed (bande à
  84 %), `0.08` ne suffisait pas — il faut `0.17`. Les VOD **officielles** n'ont
  pas ce problème : préférer la chaîne du streamer aux reuploads.
- Un `fade=t=in` en tête d'édit **noircit la première frame**, donc la vignette
  TikTok. `"fade_in": 0` dans la spec des paroles.
- La durée d'un édit paroles doit tomber **après la fin du dernier mot** dans la
  source : sinon le fondu de sortie (0,5 s) avale la fin du mot (« out » de 1,5 s
  entièrement dans le fondu, sur la v3).
- Les planches de contrôle `fps=1` + `tile` sont **décalées d'environ 1 s** :
  pour choisir un point de montage, extraire un `-ss` par vignette.
- Un `concat` de segments découpés avec un `-t` **flottant** dérive de plusieurs
  images (30 ou 31 images par segment) : quantifier chaque segment à l'image
  (`trim=end_frame`) et compter les images, pas les secondes.
- Un trailer de jeu peut **couper plus vite qu'une seconde** (0,6 s sur GTA 6) :
  vérifier une fenêtre sur trois images (début, milieu, fin), sinon le plan
  traverse une coupe et le montage saute.

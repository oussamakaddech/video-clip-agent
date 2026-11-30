# Analyse de `gtavi-claudecode` et intégration dans ce dépôt

Document de travail — 2026-11-19.
Dépôt analysé : <https://github.com/Bodila51/gtavi-claudecode>, commit `dd95d39`, licence MIT.

---

## 1. Résumé

`gtavi-claudecode` n'est pas un outil de clipping : c'est un **pack de skills
Claude Code** (16 fiches Markdown qui disent à un agent quoi faire) accompagné de
**14 scripts Python utilitaires** (≈ 2 240 lignes). Le README vend un produit
complet (« campaigns pay per 1 000 views », « in 10 minutes you have your first
clips ») ; le code, lui, ne fait que quatre choses réellement :

1. **trouver** du matériel (tendances YouTube, streams live, Twitch) ;
2. **noter** des moments dans une VOD (loudness, mots « hype », chat, heatmap) ;
3. **découper** un moment en 1080x1920 sous-titré (4 gabarits, dont la face cam) ;
4. **contrôler** le fichier avant publication.

Tout le reste (campagnes Whop/Clip, hooks, légendes, playbook, suivi des
paiements) est soit du texte de consignes pour l'agent, soit de la saisie
manuelle. Aucun envoi automatique, ce qui est cohérent avec le code.

La valeur pour ce dépôt est nette : les **signaux de scoring** et les **gabarits
de rendu** de l'amont complètent `clipagent` là où il est faible (pas de signal
audio, pas de heatmap, pas de rendu « face cam au-dessus / jeu en dessous »).
C'est cette partie qui a été copiée et branchée ; l'habillage « business » a été
laissé de côté.

---

## 2. Cartographie du dépôt amont

### Scripts (ce qui tourne vraiment)

| Fichier | Lignes | Rôle | Utilisable ici |
|---|---:|---|---|
| `scripts/common.py` | 43 | chemins, `yt-dlp`, `ffmpeg`, `ffprobe`, JSON | oui (patché) |
| `scripts/moments.py` | 163 | score les moments d'une VOD et écrit `candidates.json/md` | oui |
| `scripts/cut.py` | 255 | rend un candidat en 1080x1920 + ASS + hook | oui |
| `scripts/facecam.py` | 535 | trouve la webcam du streamer (YuNet + bordure) | oui |
| `scripts/check.py` | 76 | contrôle avant publication | oui |
| `scripts/trends.py` | 46 | vidéos récentes classées en vues/heure | oui |
| `scripts/streams.py` | 130 | streams live (YouTube, Twitch sans clé, Kick) | oui |
| `scripts/twitch.py` | 122 | GQL public Twitch + chat IRC anonyme | oui |
| `scripts/live.py` | 264 | enregistre un live et coupe aux pics de chat | oui (non testé ici) |
| `scripts/translate.py` | 135 | versions ES/PT/DE/RU + voix de synthèse | non (dépendances absentes) |
| `scripts/secrets_map.py` | 217 | base de spots cachés depuis les transcriptions | oui (hors vidéo) |
| `scripts/questions.py` | 203 | questions Reddit → brouillons « HOW TO » | oui (hors vidéo) |
| `scripts/payouts.py` | 49 | journal de paiements CSV | oui (hors vidéo) |

### Skills (consignes, pas de code)

`setup`, `campaign-finder`, `trend-radar`, `stream-finder`, `moment-finder`,
`live-mode`, `twitch-reaction`, `clip-cutter`, `hook-writer`, `rule-check`,
`multilang`, `questions-to-posts`, `secrets-map`, `cheat-codes`, `playbook`,
`learning-loop`.

Point important : **`campaign-finder` n'a aucun code**. « Reads them live »
signifie « l'agent ouvre Whop / Clip.tech avec son navigateur et recopie les
chiffres ». Rien n'est scrapé, rien n'est vérifié automatiquement — d'où la
consigne répétée « never guess a number ».

---

## 3. Les algorithmes qui valent le détour

### 3.1 Scoring des moments (`moments.py`)

Signaux calculés à la seconde sur la vidéo :

```
loud  = smooth(clip(z(dB - moyenne_mobile_30s), 0, ∞), 3)      # sauts au-dessus du niveau local
hype  = z(nb mots "no way|omg|bro|insane|crazy|wtf|…" par s)    # regex anglaise
heat  = heatmap YouTube "most replayed" (si disponible)
chat  = z(pics de messages/s, emoji/MAJ comptés double)

score = 1.0·loud + 0.8·clip(z(hype),0) + 2.0·clip(z(heat),0) + 1.5·chat_z
```

Fenêtres : 15 à 40 s, démarrées vers le pic, **recadrées sur les mots** de la
transcription (`début - 0.3 s`, `fin + 0.6 s`), sans recouvrement (masque
booléen). Un signal absent est ignoré, pas simulé.

Ce qui est bon : la normalisation par niveau local (un pic dans un passage
calme compte plus qu'un pic dans une fusillade), le recadrage sur les mots, le
poids fort de la heatmap quand elle existe.

Ce qui manque : la heatmap **n'est presque jamais disponible**. Sur le run de
vérification (17 vidéos GTA 6 récentes), la colonne « most replayed » était vide
pour 17/17. Le signal à 2.0 pèse donc zéro dans la pratique ; le score repose
sur loudness + mots + chat, c'est-à-dire sur des regex anglaises.

### 3.2 Rendu (`cut.py`)

- 1080x1920, 30 fps, H.264 CRF 20, AAC 160 k, `+faststart`, **loudnorm -14 LUFS**
  (TP -1.5, LRA 11) — le niveau attendu par TikTok/Reels/Shorts.
- Sous-titres ASS « karaoké » par groupes de **3 mots**, mot courant surligné en
  jaune, pop d'échelle sur le premier mot, coupure sur ponctuation ou pause
  > 0.6 s. C'est plus lisible que des sous-titres pleine phrase.
- Masquage systématique des insultes raciales, et des gros jurons sauf
  `--allow-profanity` (bon réflexe pour la monétisation).
- 4 gabarits :
  - `fill` : recadrage plein cadre 9:16 (défaut gameplay) ;
  - `blur` : vidéo entière centrée sur une copie floutée (rien n'est coupé) ;
  - `facecam` : bande caméra en haut, jeu en dessous ;
  - `react` : visage 730 px en haut, jeu 1190 px en bas, titre sur la soudure.

Deux détails soignés : `game_offset()` choisit le décalage horizontal du
recadrage 9:16 qui **évite les overlays statiques** (compteurs de viewers,
alertes, chat) en comparant 12 images échantillonnées (écart-type faible +
contours) ; et le titre `box` en `BorderStyle 3` avec `drawbox` pour vrai fond
blanc uni, pas un contour approximatif.

### 3.3 Détection de la face cam (`facecam.py`)

YuNet (ONNX 232 Ko, téléchargé au premier usage) sur 12 images réparties dans
le moment, puis :

1. garder le **cluster de visages immobile** (un visage in-game bouge, la caméra
   du streamer non) ;
2. agrandir ce visage en rectangle via une **carte de contours médiane** : la
   bordure de la webcam est une droite statique qui survit à la médiane, le
   gameplay non ;
3. trois modes : `cam` (rectangle propre), `face` (crop serré autour du visage),
   `none` (repli `blur`).

Puis `has_gameplay()` vérifie qu'il reste bien du jeu à côté de la caméra, et
`face_crop_expr()` suit le visage image par image quand aucune bordure nette
n'existe. C'est la partie la plus originale du dépôt, et la plus fragile
(elle suppose une webcam rectangulaire, statique, avec du jeu autour).

### 3.4 Contrôle avant publication (`check.py`)

Résolution, fps≈30, piste audio, durée (7-60 s par défaut, ou règles de
campagne lues dans un `campaigns.md` : `min_seconds`, `max_seconds`,
`required_hashtags`, `required_mention`), termes interdits (leak, play early,
crack, mod menu, money glitch, afk bot). Code de sortie 1 si un point échoue :
utilisable en pré-commit de publication.

---

## 4. Écarts entre le README et le code

| Promesse du README | Réalité |
|---|---|
| « 16 skills, in 10 minutes you have clips » | 14 scripts, ~2 240 lignes ; les skills sont des prompts, l'agent fait le travail |
| « campaign-finder reads campaigns live » | aucune ligne de code : navigation manuelle par l'agent |
| « chat spikes » | uniquement YouTube `live_chat` (replay ou live) et Twitch IRC ; rien pour Kick |
| « most replayed » | dépend de `yt-dlp` ; absent sur 17/17 vidéos testées |
| « 5 languages » | dépend de `deep-translator` + `edge-tts`, non installés ici |
| « make money » | aucune garantie, aucun calcul de revenu : `payouts.py` recopie des chiffres saisis |

Aucune de ces limites n'est bloquante pour l'usage « générer des clips » ; elles
le sont pour l'usage « business clé en main ».

---

## 5. Risques et pièges constatés

1. **`ffprobe` obligatoire** en amont, alors que `imageio-ffmpeg` (le repli de ce
   projet) ne fournit que `ffmpeg`. Sans correctif, `moments.py` et `cut.py`
   meurent sur `ffprobe not found`.
2. **`ffmpeg` doit être dans le `PATH`** sous son vrai nom : yt-dlp refuse le
   téléchargement par sections et le muxing sinon.
3. `common.run()` appelle `sys.exit()` : un échec réseau au milieu du pipeline
   tue le processus appelant (pas d'exception récupérable). D'où l'exécution en
   sous-processus dans le pont.
4. **Téléchargement complet en 1080p** : `moments.py` descend jusqu'à
   `--max-minutes` (90 min par défaut) avant même de transcrire. Sur une
   connexion faible, c'est l'inverse de l'approche navigateur de `clipagent`.
5. **Whisper `small` en int8 sur CPU**, sans alignement forcé : les timestamps
   de mots dérivent sur les passages musicaux, donc les sous-titres aussi.
6. Regex `HYPE` / mots vides **anglais uniquement** : sur une VOD FR/AR/ES, le
   signal « hype words » disparaît (le reste tient).
7. Pas de test, pas de CI, pas de retry HTTP, pas de gestion du 9:16 en entrée
   (le code suppose du 16:9).
8. `cut.py` exige un `candidates.json` : il n'existe pas de mode « je donne
   juste début/fin » sans passer par `moments.py` (contournable avec
   `--start/--end`, mais le fichier doit exister).

---

## 6. Ce qui a été intégré dans ce dépôt

| Élément | Emplacement |
|---|---|
| Scripts + skills amont (copie fidèle) | `integrations/gtavi/` |
| Licence MIT et attribution | `integrations/gtavi/LICENSE`, `README.md` |
| Pont `ffmpeg`/`ffprobe` (PyAV) | `integrations/gtavi/scripts/compat.py` |
| Correctif `tool()` / `ffprobe()` | `integrations/gtavi/scripts/common.py` (2 fonctions) |
| YuNet local au lieu du téléchargement | `integrations/gtavi/scripts/facecam.py` (1 fonction) |
| CLI unifiée + pipeline `run` | `scripts/gta6.py` |
| Style visuel GTA 6 (habillage, étalonnage, CTA) | `scripts/gta6_style.py` (`docs/gta6-style.md`) |
| Tests de la logique ajoutée | `tests/test_gta6_wrapper.py` (6 tests) |
| Espace de travail (ignoré par git) | `output/gta6/` |

Choix assumés :

- **copie plutôt que sous-module** : le dépôt amont n'a pas de version publiée,
  un `git submodule` casserait au premier `push` de l'auteur ; une copie datée
  avec commit noté est plus prévisible ;
- **patch minimal** (deux fonctions) plutôt qu'un fork : la mise à jour se fait
  en recopiant `scripts/` et `skills/` ;
- **aucune dépendance ajoutée** : PyAV est déjà là (faster-whisper), le reste
  utilise `imageio-ffmpeg` et `yt-dlp` déjà présents ;
- **hooks heuristiques assumés** : sans clé LLM, le pont propose 3 accroches
  tirées de la transcription (ouverture réelle, phrase la plus « énergique »,
  version mots-clés) et le dit dans le rapport. Rien n'est inventé.

## 7. Prochaines briques à porter dans `clipagent`

Par ordre de rapport valeur/effort :

1. **Signal loudness** (`moments.audio_rms`) dans `clipagent/scoring.py` : ~40
   lignes, pur, testable, comble le trou « mouvement + chat seulement ».
2. **Signal heatmap** : récupérer `heatmap` via yt-dlp quand il existe et le
   brancher comme pondération ; prévoir l'absence (c'est le cas normal).
3. **Sous-titres karaoké 3 mots** : `clipagent/subtitles.py` produit des blocs
   de phrase ; le rendu mot-à-mot surligné est un vrai gain de rétention.
4. **`game_offset`** : choisir le cadrage horizontal qui évite les overlays
   statiques, réutilisable pour tout clip de stream 16:9.
5. **Découverte sans clé** (`streams.py` + `twitch.py`) : complète le mode
   `browse` par une source d'URLs, sans compte ni clé API.

## 8. Résultats du premier run (2026-11-19)

Source : `TmarTn2 — GTA 6 - Stealing a Jet From the Military Base` (13 min,
2,2 M vues), via `scripts/gta6.py run … --layout fill`.

| Étape | Mesure |
|---|---|
| Téléchargement 1080p (408 Mo) | ~80 s |
| Transcription `small` int8 CPU (13 min d'audio, 2 053 mots) | ~4 min 20 (≈3x temps réel) |
| Candidats retenus | 8 (scores 2,7 à 4,2), fenêtres 36-40 s |
| Rendu d'un extrait de 40 s (1080x1920, CRF 20) | ~60 s, 31-60 Mo |
| Contrôle `check.py` | PASS sur les 5 extraits livrés |

Sortie : `output/gta6/clips/` (5 mp4 nommés, vignettes, légendes par plateforme)
et `output/gta6/jobs/<id>/` (VOD, transcription mot-à-mot, `candidates.md`).

Constats à retenir :

- la chaîne tient debout sans GPU ni binaire système, mais reste **lente sur
  CPU** ; sur une VOD d'une heure, compter ~20 min de transcription ;
- `moments.py` sort **8 candidats pour 13 min**, dont plusieurs quasi identiques
  (trois extraits de la même poursuite en jet) : la diversité n'est pas gérée,
  il faut choisir à la main ou ajouter un écart minimum entre extraits ;
- les fenêtres font 36-40 s alors que le playbook vise 7-30 s : le recadrage sur
  les mots rallonge systématiquement la coupe ;
- le layout `fill` coupe les bords du HUD (minimap, compteurs) mais donne un
  rendu plein cadre correct ; `blur` garde tout mais laisse deux bandes floues.


# Shorts scriptés — reproduire le format « Viceprint »

Le short `youtube.com/shorts/uz-Iq7nCfnA` (*Get STRONGER FAST in GTA 6! (Secret
Workout)*, chaîne **Viceprint**) sert de référence de format. Ce document décrit
ce qu'il est, ce qui a été repris, et comment en produire d'autres avec nos
propres images.

## 1. Ce qu'est le short de référence

| Mesure | Valeur |
|---|---|
| Identifiant | `uz-Iq7nCfnA` |
| Chaîne | Viceprint |
| Durée | 57,2 s |
| Format | 1080 × 1920, 30 fps, VP9 + Opus |
| Publication | 20/11/2026 |
| Vues / likes | 11,87 M / 220 k |

Ce n'est **pas un extrait de VOD** : c'est un montage scripté.

- **Voix off continue**, du premier au dernier mot, sans respiration longue.
- **Un texte plein cadre par phrase**, en blanc, contour noir épais, qui résume
  la phrase plutôt qu'il ne la transcrit.
- **Plans de 1 à 3 s** de gameplay (le montage est plus rapide que la parole),
  aucun face cam du streamer.
- **Aucun silence** : la voix porte le rythme, la musique/le jeu reste en fond.
- **CTA explicite** dans les 3 dernières secondes (« Share this with your
  friends… »).

Le script suit une boucle de guide : promesse (0–3 s) → étapes numérotées
(3–45 s) → révélation (« and the best part? ») → astuce finale → CTA. La
transcription complète est dans `output/gta6/shorts/reference/`.

## 2. Ce que nous reproduisons

`scripts/gta6_short.py` construit le même objet à partir de nos sources GTA 6 :
une **spec JSON** décrit des *beats*, chaque beat = un plan + une phrase.

```json
{
  "credit": "@IShowSpeed",
  "cta": "Follow for more GTA 6",
  "voice": "Microsoft David Desktop",
  "rate": 1,
  "layout": "fill",
  "beats": [
    {
      "source": "C:\\…\\output\\gta6\\sources\\speed-finale-4h30.mp4",
      "start": 1117,
      "end": 1123.5,
      "text": "This is the final mission of GTA 6.",
      "label": "THE LAST MISSION"
    }
  ]
}
```

- `text` : la phrase prononcée par la voix off.
- `label` : le texte affiché (facultatif ; à défaut, la phrase elle-même).
  Tenir en 3 lignes de 22 caractères.
- `start` / `end` : fenêtre dans la source (secondes absolues du fichier).
- `focus` : cadrage horizontal du 9:16 (facultatif, 0 → 1, défaut 0,5 = centre).
  La source paysage est rognée autour de ce point : `0,25` pour un sujet à
  gauche, `0,75` à droite. À régler sur une image du plan, pas au hasard.

### Principe : la voix commande le montage

Chaque phrase est d'abord **synthétisée** (`scripts/tts.ps1`, System.Speech,
100 % hors ligne), puis sa durée réelle devient celle du plan (+ 0,22 s de
respiration). Conséquences :

- impossible de désynchroniser texte et image : le timeline est calculé **après**
  la synthèse ;
- si la fenêtre source est plus courte que la phrase, le plan est **allongé dans
  la même source** (on ne fige pas l'image) ;
- si elle est plus longue, le plan est **coupé** : c'est la voix qui décide.

### Rendu

Un seul passage ffmpeg : N entrées (`-ss`/`-t` par plan), concaténation vidéo,
concaténation audio, voix mixée sur le jeu à −16 dB, `loudnorm` à −14 LUFS,
ASS incrusté par libass, H.264 CRF 19.

```powershell
.\.venv\Scripts\python.exe scripts\gta6_short.py `
  --spec output\gta6\shorts\final-mission-v2.json `
  --out  output\gta6\shorts\final-mission-v2.mp4 `
  --work output\gta6\shorts\_work_v2
```

`--work` garde les WAV de synthèse, la piste voix et le `.ass` : indispensable
pour retoucher une phrase sans tout refaire.

## 3. Choix de mise en page

- **Position du texte** : `LINE_Y = 470` (zone haute, au-dessus de l'interface
  TikTok/Reels). Le premier beat est en 96 px, les suivants en 88 px.
- **Crédit** : `CREDIT_Y = 262`, volontairement **sous** le logo du streamer
  présent dans l'image source — sinon les deux se superposent.
- **CTA** : `CTA_Y = 1640`, posé 0,6 s avant le dernier beat.
- **Cadrage** : `fill` (9:16 plein) pour l'action centrée ; `blur` pour les plans
  larges où le plein format couperait les personnages.

## 4. Pièges

- **`Set-Content -Encoding UTF8` écrit un BOM** : la spec est lue en
  `utf-8-sig`.
- **Les sources contiennent de la nudité** (PNJ de GTA 6) : vérifier chaque
  fenêtre à la frame avant de la garder. Sur la VOD Speed, `1171–1178` montre un
  PNJ nu — écarté au profit de `1164–1171`.
- **La voix `Microsoft David Desktop` est robotique.** Elle passe pour un
  montage « guide », mais pour un rendu plus naturel il faudra une vraie voix
  (enregistrement ou TTS neural hors ligne) : la spec n'a pas à changer.
- **`label` trop long** : le texte est tronqué à 3 lignes ; garder ≤ 66
  caractères utiles.
- **Le rognage 9:16 tranche l'interface du jeu** : une infobulle à cheval sur le
  bord donne un mot coupé (« overy ») qui trahit le montage. Décaler `focus`
  jusqu'à ce que le panneau soit entièrement dedans ou entièrement dehors.
- **Un sujet qui marche** sort du cadre à `focus` fixe : préférer un plan où il
  reste dans la fenêtre pendant toute la phrase (le plan est coupé à la durée de
  la voix, pas à la fin du mouvement).
- Le script exige des **chemins absolus** dans la spec (ffmpeg est lancé avec un
  autre répertoire de travail).

## 5. Tests

`tests/test_gta6_short.py` couvre la logique pure : durée des plans, extension
de fenêtre, continuité du timeline, ASS (un événement par plan, crédit, CTA,
échappement, retour à la ligne), commande ffmpeg (entrées, concat, mixage,
`loudnorm`, échappement du chemin ASS). Aucun binaire, aucune synthèse vocale.

## 6. Édit « paroles » — un mot par écran

Le TikTok `tiktok.com/@travitoeditz3500/video/7711093492600114464` (18,6 s) est
un **montage de plans cinématiques** sur *Burn This Shit Down* (Travis Scott,
GTA VI) : un seul mot de la chanson à la fois, géant, rose semi-transparent, qui
change **sur l'attaque du mot chanté**. Aucune voix off, aucun CTA : c'est la
chanson qui commande.

`scripts/lyric_edit.py` construit le même objet :

```powershell
.\.venv\Scripts\python.exe scripts\lyric_edit.py `
  --spec output\gta6\shorts\lyrics-travisscott-v2.json `
  --out  output\gta6\shorts\lyrics-travisscott-v2.mp4 `
  --work output\gta6\shorts\_work_lyrics_v2
```

### La spec

```json
{
  "audio": "output/gta6/sources/trailers/full.webm",
  "audio_start": 21.0,
  "duration": 24.6,
  "fade_in": 0.0,
  "title": "TRAVI$ SCOTT",
  "title_from": 0.95,
  "title_to": 2.05,
  "credit": "GTA VI · Rockstar Games  ·  Burn This Shit Down · Travis Scott",
  "words": [{"text": "GRAB", "start": 0.22}, {"text": "REVOLVER", "start": 1.02}],
  "shots": [
    {"source": "output/gta6/sources/trailers/launch_4k.mp4",
     "start": 61.30, "end": 62.50, "focus": 0.5, "bars": 0.05556}
  ]
}
```

- `words[].start` : temps **relatifs au segment audio** (0 = début du clip).
  Un mot reste affiché jusqu'au début du suivant : c'est la voix qui décide.
  `end` explicite possible, mais jamais au-delà du mot suivant.
- `shots` : fenêtres posées bout à bout ; si le total ne couvre pas la durée, le
  dernier plan est **allongé dans sa source** (jamais d'image figée). Viser une
  somme de fenêtres ≈ durée + 0,2 s.
- `focus` : cadrage horizontal du 9:16 (0 → 1, défaut 0,5).
- `bars` : bandes noires de la source en fraction de la hauteur (0,10 pour un
  trailer 2.22:1, 0,05556 pour 2:1). Retirées **avant** le crop 9:16.
- `title` / `title_from` / `title_to` / `title_size` : carton creux (contour
  seul). `title_size` (défaut 100) se réduit pour un titre long.
- `fade_in` : durée du fondu d'entrée (défaut 0,25 s). **0 = première image
  pleine**, indispensable pour la vignette TikTok.

### Le texte

`fit_size` choisit la taille pour que le mot tienne dans `FIT_WIDTH` (1000 px) à
partir de la table `WIDTHS`, qui mesure l'encre de chaque capitale rendue par
libass (fs = 200) plus l'interlettre (0,069 em). Une moyenne « 0,55 em par
lettre » ne marche pas : « BURN » débordait, « IT » était minuscule.

L'apostrophe est dans la table (0,190 em) : « DON'T », « IT'S », « THROWIN' » et
« GON' » s'affichent avec, sinon on lit des fautes.

### Pièges

- **Fondu d'entrée = vignette noire.** TikTok prend la première frame comme
  couverture : `fade=t=in` la rend noire, et le premier mot (souvent à 0,2 s)
  sort du noir. Mettre `"fade_in": 0`.
- **Couper la fin au milieu d'un mot.** La durée du clip doit tomber après la
  fin du dernier mot dans la source, sinon le fondu de sortie (0,5 s) l'étouffe.
  Vérifier `end` du dernier mot dans la transcription avant de fixer `duration`.
- **Les timings Whisper sont ceux de la voix**, pas d'une grille : un mot tenu
  (« burn », 2,26 s) reste affiché 2,26 s. Ce n'est pas un trou — changer le plan
  à ce moment-là pour que l'image ne se fige pas.
- **Les trailers sont letterboxés** : sans `bars`, les bandes noires restent
  dans le cadre 9:16.
- **Le crop 9:16 ne garde que 56 % de la largeur** : un plan de groupe perd les
  personnages latéraux, un visage au bord est tranché. Vérifier chaque fenêtre à
  la frame (extraction `-ss` directe, pas une planche `fps=1` — décalée d'~1 s).
- **Le texte large entre sous l'interface TikTok** : `FIT_WIDTH` = 1000 laisse
  40 px de marge, mais la colonne de boutons de droite occupe ~15 % de la
  largeur. Les mots de plus de 8 lettres sont partiellement recouverts à
  l'affichage — les créditer dans la légende, pas seulement en bas de cadre.
- **La chanson n'est pas libre** (Travis Scott / Rockstar) : voir
  `output/gta6/shorts/README.md`, section « Droits ».

### Tests

`tests/test_lyric_edit.py` couvre la logique pure : largeur mesurée des mots,
`fit_size`, cadence (un mot jusqu'au suivant, borne de durée, chevauchements),
pose des plans (continuité, allongement du dernier, couverture), ASS (un
événement par mot, carton creux, `title_size`, crédit, échappement), commande
ffmpeg (crop 9:16, `bars` avant le crop, concat, fondu de sortie, ouverture sans
fondu). Aucun binaire, aucun audio.

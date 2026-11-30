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

## 7. Short « hype » — coupes sur le beat

Troisième format : **pas de voix off**, c'est la musique qui commande. Une coupe
à chaque temps (ou tous les deux temps), un **punch-in** de 1,0 à 1,1 en 0,12 s
sur chaque plan, un **flash blanc** d'une à deux images sur la coupe, et un texte
court en capitales jaunes qui claque au centre. Le carton d'accroche reste en
haut pendant 1,5 s. Format court : 10 à 15 s.

```powershell
.\\.venv\Scripts\python.exe scripts\hype_beats.py `
  output\gta6\sources\trailers\full.webm --start 62.05 --duration 12 --json

.\\.venv\Scripts\python.exe scripts\hype_edit.py `
  --spec output\gta6\shorts\hype-vice-city.json `
  --out  output\gta6\shorts\hype-vice-city.mp4 `
  --work output\gta6\shorts\_work_hype_vice_city
```

### La spec

```json
{
  "audio": "output/gta6/sources/trailers/full.webm",
  "audio_start": 62.05,
  "duration": 12.0,
  "bpm": 119.56,
  "beat_offset": 0.0,
  "cut_every": 2,
  "punch": 1.10,
  "flash": 0.05,
  "hook": "GTA 6 IS INSANE",
  "hook_to": 1.6,
  "credit": "GTA VI · Rockstar Games  ·  Burn This Shit Down · Travis Scott",
  "captions": [
    {"text": "BURN THIS SHIT DOWN", "start": 0.0},
    {"text": "WE BOUT TO", "start": 4.95}
  ],
  "shots": [
    {"source": "output/gta6/sources/trailers/launch_4k.mp4",
     "start": 59.43, "focus": 0.5, "bars": 0.05556}
  ]
}
```

- `bpm` / `beat_offset` : tempo et phase. `hype_beats.py` les estime par flux
  spectral + autocorrélation (aucune dépendance hors numpy). Décaler
  `audio_start` pour que le premier temps tombe sur 0, puis `beat_offset: 0`.
- `cut_every` : 1 = une coupe par temps (0,5 s à 120 BPM), 2 = tous les deux
  temps (1 s, rythme « fast edit »). Une coupe plus proche que 0,25 s du début
  est ignorée.
- `shots` : une fenêtre par coupe, **dans l'ordre**. La durée vient du beat, pas
  de la spec. Si la liste est plus courte que le nombre de coupes, elle boucle.
- `captions` : un texte reste affiché jusqu'au suivant ; `start` est relatif au
  clip. `hook` est le carton jaune du haut, `hook_to` sa durée.
- `punch` (défaut 1,10) et `flash` (défaut 0,05 s) se règlent par clip.

### Les coupes tombent sur l'image

Chaque segment est **quantifié au nombre d'images** (`trim=end_frame=N`,
`setpts=PTS-STARTPTS`) avant le `concat`. Sans cela, `-t 1,0037` donne 30 ou 31
images selon l'arrondi et la grille dérive de plusieurs images sur 12 plans : les
coupes ne tombent plus sur la musique et chaque plan montre la fin du précédent.
La somme des `N` vaut exactement `duration × 30`.

### Choisir les fenêtres

Un plan hype dure 1 s : la fenêtre source doit être **un seul plan**, sans coupe
interne. Les trailers de GTA 6 sont montés très vite (parfois 0,6 s par plan) :
une fenêtre prise « au feeling » traverse deux ou trois plans.

1. `ffmpeg -vf "scale=320:-2,select='gt(scene,0.18)',showinfo"` liste les coupes
   (le seuil 0,30 en rate).
2. Choisir un intervalle d'au moins 1,2 s et démarrer 0,1 s après le début.
3. Vérifier **trois images** du rendu (début, milieu, fin de chaque plan) : une
   planche `fps=1` est décalée d'environ 1 s et ne suffit pas.

### Pièges

- **Flash sur la première coupe.** Il rendrait la première image blanche — donc
  la vignette TikTok. Le moteur ne flashe jamais la coupe 0 ; le texte, lui, est
  visible dès la première image (pas de fondu d'entrée).
- **Les coupes dérivent** si on laisse ffmpeg choisir la durée des segments :
  voir « Les coupes tombent sur l'image ».
- **Un trailer peut couper plus vite qu'une seconde.** Dans ce cas, prendre
  `cut_every: 1` (0,5 s) ou choisir un autre moment ; ne pas allonger la fenêtre
  pour « tenir » 1 s.
- **`bars` avant le crop** : les trailers sont letterboxés (0,10 pour du 2.22:1,
  0,05556 pour du 2:1).
- **Le texte jaune sur fond clair** (plage, ciel) reste lisible grâce au contour
  noir épais, mais éviter de le poser sur un visage : `CAPTION_Y` = 1150.
- **Droits** : même problème que l'édit paroles (chanson + images Rockstar).

### Tests

`tests/test_hype_edit.py` couvre la grille de beats (tempo, `cut_every`, phase,
offset trop proche du début), la pose des coupes (continuité, bouclage des
plans, couverture), les textes (tri, bornage, blancs), l'ASS (un événement par
texte, carton, crédit, échappement), la commande ffmpeg (crop 9:16, `bars`
avant le crop, punch, flash sauf la première coupe, `trim` au nombre d'images,
sortie). `tests/test_hype_beats.py` vérifie l'estimation sur une piste de clics
synthétique. Aucun binaire, aucun audio réel.

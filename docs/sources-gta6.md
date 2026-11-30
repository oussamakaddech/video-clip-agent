# Trouver des sources GTA 6 (et éviter les pièges)

Un clip ne vaut que ce que vaut sa source. Ce document liste ce qui a été
**vérifié** (téléchargement réel, frame contrôlée) et la procédure pour évaluer
une nouvelle VOD en moins de cinq minutes.

## 1. Vérifié le 21/11/2026

| Chaîne | Vidéo | Durée | Vues | Sous-titres incrustés |
|---|---|---|---|---|
| **IShowSpeed** (officiel) | `OIeLbmyraRQ` — BEATING GTA 6 (FINAL MISSION) | 368 min | 21,7 M | **aucun** |
| IShowSpeed (officiel) | `qSyo5d-dVzA` — PLAYING GTA 6 EARLY ACCESS | 1 425 min | 67,8 M | aucun |
| IShowSpeed (officiel) | `hwSg39yIBGU` — PLAYING GTA 6 RIGHT NOW | 1 421 min | 37,3 M | aucun |
| Kai Cenat Live | `VZqAPdUvqnQ` — DAY 1 | 695 min | 12,2 M | à vérifier |
| Kai Cenat Live | `dSDUAAr-w_g` — FINALE | 456 min | 2,7 M | à vérifier |
| Jynxzi | `k3esjgmbphQ` — PLAYING GTA 6 FOR THE FIRST TIME | 466 min | 3,4 M | à vérifier |
| theRadBrad | `rQLEb0W7REo` — Walkthrough Part 1 | 67 min | 9,0 M | à vérifier |
| MKIceAndFire | `YDNs_sPEcJc` — Walkthrough 4K (no commentary) | 261 min | 11,2 M | à vérifier |
| **SpeedUniverse** (reupload) | `kR8bhkVAgBY` — First Time Playing | 34 min | 1,3 M | **oui, à 84 %** |

Formats : les VOD officielles arrivent en **AV1 1920x1080 60 fps** (stream `399`
+ audio `140`). `imageio-ffmpeg` (ffmpeg 9) les décode sans problème.

## 2. Les trois pièges

1. **Sous-titres incrustés** : uniquement sur les reuploads (SpeedUniverse et
   compagnie). Ils se trouvent à ~84 % de la hauteur, pas dans les 8 % du bas —
   voir `docs/gta6-style.md` (`trim = 1 - haut de la bande`).
2. **Chaîne non officielle** : un reupload peut couper le début, changer le
   cadrage, ou remixer l'audio. Le crédit doit alors nommer *le reuploader*.
3. **VOD de 6 à 24 h** : les 20 premières minutes sont de l'intro/menu. Il faut
   choisir une fenêtre avant de télécharger.

## 3. Procédure (≈ 4 min)

```powershell
# 1. chercher (titre, durée, vues)
.\.venv\Scripts\python.exe scripts\yt_search.py "GTA 6 stream 2026" 15

# 2. la heatmap « most replayed », quand elle existe, donne la fenêtre
.\.venv\Scripts\python.exe scripts\yt_window.py "https://www.youtube.com/watch?v=<id>"

# 3. pas de heatmap : sonder l'énergie audio à plusieurs offsets
#    (6 × 40 s), puis classer
.\.venv\Scripts\python.exe scripts\audio_energy.py <dossier-des-sondes>
```

Sur `OIeLbmyraRQ` (368 min) : `p16200` (4 h 30) sort à −12,8 dB, `p9000` à
−13,8 dB, `p19800` à −24,8 dB (fin de partie, calme). La fenêtre retenue est
donc **4 h 30 → 4 h 50**.

```powershell
# 4. télécharger la seule fenêtre utile (20 min, ~200 Mo)
$env:PATH = "$PWD\output\gta6\bin;$env:PATH"
.\.venv\Scripts\python.exe -m yt_dlp -f "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b" `
    --merge-output-format mp4 --download-sections "*16200-17400" `
    -o "output\gta6\sources\speed-finale-4h30.mp4" "https://www.youtube.com/watch?v=OIeLbmyraRQ"

# 5. analyser (le pont accepte un fichier local : aucune re-téléchargement)
.\.venv\Scripts\python.exe scripts\gta6.py moments "output\gta6\sources\speed-finale-4h30.mp4" `
    --top 6 --max-minutes 20
```

Les horodatages des candidats sont alors **relatifs au fichier local** : c'est
exactement ce qu'attend `gta6.py style`, mais ils ne correspondent plus à la
timeline YouTube. Pour citer un moment dans une légende, ajouter l'offset
(4 h 30 ici).

## 4. Contrôle avant de rendre

```powershell
# une frame de la zone où tombent les sous-titres de la source
output\gta6\bin\ffmpeg.exe -v error -y -ss 1200 -i <source.mp4> -frames:v 1 shot.jpg
```

- pas de texte incrusté → rendu direct, cadrage 16:9 → 9:16 plein (le meilleur) ;
- texte incrusté → mesurer le haut de la bande, `--trim-bottom` en conséquence,
  et accepter un cadrage plus serré ;
- source de nuit / menu → préférer une autre fenêtre : les sous-titres d'un
  menu n'intéressent personne.

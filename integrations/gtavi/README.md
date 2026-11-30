# gtavi-claudecode (copie locale)

Copie de travail du plugin **gtavi-claudecode** de Bodila51, utilisée par
`scripts/gta6.py` pour produire des extraits verticaux GTA 6 depuis ce dépôt.

- Dépôt amont : <https://github.com/Bodila51/gtavi-claudecode>
- Commit copié : `dd95d393c6f74fe2ac14b0239f8826691e5dcb0e` (branche `main`)
- Licence : MIT (`LICENSE`, Copyright (c) 2026 Bodila51) — le texte de licence
  est conservé tel quel, il couvre le code, pas les vidéos clipées.
- Copié le 2026-11-19.

## Ce qui vient de l'amont, sans modification

| Chemin | Contenu |
|---|---|
| `scripts/` | 14 scripts Python (hors `compat.py`, ajout local) |
| `skills/` | 16 fiches `SKILL.md` : ce sont des **consignes pour un agent**, pas du code |
| `requirements.txt` | dépendances déclarées par l'amont |
| `UPSTREAM-README.md` | README d'origine (promesses commerciales incluses) |

## Correctifs locaux (les seuls écarts avec l'amont)

1. **`scripts/compat.py` (ajouté)** — pont pour cette machine :
   `imageio-ffmpeg` fournit un binaire `ffmpeg` mais **pas `ffprobe`**.
   `compat.probe_json()` reproduit la sortie `ffprobe -show_format -show_streams`
   avec **PyAV** (déjà installé pour faster-whisper), avec repli `ffmpeg -i`.
   `compat.ensure_path()` crée `output/gta6/bin/ffmpeg.exe` (lien dur, pas de
   copie de 80 Mo) parce que yt-dlp et les scripts appellent `ffmpeg` par son nom.
2. **`scripts/common.py`** — deux fonctions seulement :
   - `tool(name)` : repli sur `compat.resolve_tool()` quand le binaire n'est pas
     dans le `PATH` ;
   - `ffprobe(path)` : sans binaire `ffprobe`, renvoie `compat.probe_json(path)`
     (même forme JSON, donc aucun appelant amont n'est modifié).
3. **`scripts/facecam.py`** — `model_path()` utilise d'abord le YuNet déjà
   présent dans `data/` au lieu de le retélécharger depuis GitHub.

Aucune autre ligne de logique amont n'est touchée. Pour mettre à jour : recopier
`scripts/` et `skills/`, puis réappliquer ces deux correctifs.

## Style GTA 6 (ajout local, pas dans l'amont)

`scripts/gta6_style.py` à la racine du dépôt construit son propre ASS et sa
propre commande ffmpeg (pastille « GTA 6 », accroche animée, karaoké rose,
étalonnage + vignettage, CTA). Il réutilise seulement `cut.clean()` pour le
masquage des insultes. Détails et commandes : `docs/gta6-style.md`.

## Comment l'utiliser ici

Toujours passer par le pont, jamais par les scripts amont directement (sinon
`ffmpeg` et l'espace de travail ne sont pas réglés) :

```powershell
.\.venv\Scripts\python.exe scripts\gta6.py setup
.\.venv\Scripts\python.exe scripts\gta6.py trends --hours 24
.\.venv\Scripts\python.exe scripts\gta6.py streams --query "gta 6"
.\.venv\Scripts\python.exe scripts\gta6.py run "<url>" --clips 3 --max-minutes 25 --layout fill
```

Sorties dans `output/gta6/` (ignoré par git) : `jobs/<id>/candidates.md`,
`jobs/<id>/edits/clip_<n>.mp4`, `jobs/<id>/report.md`, `trends.md`, `streams.md`.

## Dépendances amont non installées

`truststore` (magasin de certificats Windows), `deep-translator` et `edge-tts`
(commande `translate`). Elles ne sont nécessaires que pour `translate.py` ;
les commandes `streams`/`trends`/`moments`/`cut`/`check` fonctionnent sans.

## Portée

Projet de fan, non affilié à Rockstar Games, Take-Two ni Anthropic. Clipper une
VOD de quelqu'un d'autre suppose son accord ou les termes d'une campagne de
clipping : la licence MIT ne couvre que le code.

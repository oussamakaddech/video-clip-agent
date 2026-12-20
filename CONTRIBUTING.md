# Contribuer à clipagent

Merci de votre intérêt pour **clipagent** ! Les contributions (code,
documentation, tests, rapports de bugs, idées) sont les bienvenues.

## Signaler un bug ou proposer une fonctionnalité

1. Vérifiez d'abord les [issues existantes](https://github.com/oussamakaddech/video-clip-agent/issues).
2. Ouvrez une issue via les gabarits (*Bug report* ou *Feature request*).
3. Pour les bugs, indiquez : version de Python, système, commande exécutée,
   sortie d'erreur complète et étapes de reproduction.

## Développement local

```powershell
# 1. Cloner et créer l'environnement
git clone https://github.com/oussamakaddech/video-clip-agent.git
cd video-clip-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Installer en mode développement
pip install -e ".[dev]"

# Optionnel : ffmpeg système (sinon imageio-ffmpeg est utilisé)
winget install Gyan.FFmpeg
```

## Tests et qualité

La suite doit passer **sans réseau, sans clé API et sans binaire externe** :

```powershell
.\.venv\Scripts\python.exe -m pytest           # 326 tests
.\.venv\Scripts\python.exe -m pyflakes (git ls-files '*.py')
```

Sous PowerShell, pour pyflakes :

```powershell
$files = git ls-files '*.py'
.\.venv\Scripts\python.exe -m pyflakes @files
```

## Règles d'architecture

Avant toute pull request, gardez ces invariants (détaillés dans `AGENTS.md`) :

- **Le LLM ne fait que proposer.** Toute validation (bornes, durées, doublons,
  recouvrement, ancrage, diversité) vit dans `clipagent/selection.py`, logique
  pure et testée.
- **Les commandes ffmpeg sont séparées de leur exécution** (`build_*` vs
  `render_*`) pour rester testables sans binaire.
- **Les imports lourds sont différés** (`agents`, `faster_whisper`, `cv2`,
  `playwright`, `imageio_ffmpeg`) : la suite de tests tourne sans eux.
- **Repli sans clé API** : le pipeline ne doit jamais échouer à cause du LLM.
- **Ne committez jamais de secret** (`.env`, jetons OAuth) ni de média lourd.

## Pull requests

1. Créez une branche depuis `main` (`feat/...`, `fix/...`, `docs/...`).
2. Ajoutez ou adaptez les tests pour tout changement de comportement.
3. Vérifiez que `pytest` et `pyflakes` passent localement.
4. Rédigez un titre clair et une description concise (contexte, changement,
   tests effectués).
5. Liez l'issue correspondante le cas échéant.

## Commits

Style conseillé : phrase courte à l'impératif ou au participe, en français,
ex. `Ajoute le cache de transcription`, `Corrige la détection de webcam`.

## Documentation

Les guides vivent dans `docs/` et `README.md`. Si vous ajoutez un script ou
un format, ajoutez une entrée dans `README.md`, `AGENTS.md` et `CHANGELOG.md`.

En participant, vous acceptez le [Code de conduite](CODE_OF_CONDUCT.md).

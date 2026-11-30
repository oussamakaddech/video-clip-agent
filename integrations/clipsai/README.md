# ClipsAI (copie de référence)

Copie datée du dépôt [ClipsAI/clipsai](https://github.com/ClipsAI/clipsai),
licence MIT (voir `LICENSE`), commit
`8e73c8adc112c745b84ec240f11a91457bfd3141` (version 0.2.1, 17 janvier 2024).

```text
upstream : https://github.com/ClipsAI/clipsai.git
commit   : 8e73c8adc112c745b84ec240f11a91457bfd3141
date     : 2024-01-17
licence  : MIT
copié le : 2026-11-20
```

## Contenu de la copie

Seul le paquet Python est repris (`clipsai/`), plus `LICENSE` et le README
amont renommé `UPSTREAM-README.md`. Les éléments propres à la publication
(`report/`, `sandbox/`, `tests/`, `setup.py`) ne sont pas copiés : ils ne
servent pas de référence algorithmique.

## Statut : référence, pas exécutable

**Ce code ne tourne pas dans ce projet.** Il demande `torch`, `whisperx`,
`sentence-transformers` et `pyannote` (plus un jeton Hugging Face pour le
recadrage). Ce poste est en CPU sans CUDA ; installer `whisperx` imposerait
~2 Go de dépendances pour un résultat déjà couvert par `faster-whisper` et
`ffmpeg`.

Ce qui a été repris, c'est **l'algorithme**, réécrit sans dépendance dans
`clipagent/narrative.py` :

| Amont | Reprise locale |
|---|---|
| `TextTiler.text_tile` (gap scores, lissage, profondeur, coupure) | `narrative.text_tile` (mêmes étapes, vecteurs lexicaux) |
| `ClipFinder.find_clips` (fusion hiérarchique multi-échelles) | `narrative.find_clips` |
| `_remove_duplicates` (écart < 15 s) | `narrative._is_duplicate` |
| `TextEmbedder` (`all-roberta-large-v1`, 1,4 Go) | `narrative.vector` (sac de mots normalisé) |

Voir `docs/clipsai-analyse.md` pour l'analyse complète et les écarts assumés.

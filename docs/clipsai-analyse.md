# ClipsAI — analyse et intégration

Dépôt : <https://github.com/ClipsAI/clipsai> · commit
`8e73c8adc112c745b84ec240f11a91457bfd3141` (v0.2.1, 2024-01-17) · licence MIT.
Copie de référence : `integrations/clipsai/`.

## 1. Ce que fait ClipsAI

Une bibliothèque (pas un service) qui transforme une vidéo longue **audio-centrée**
(podcast, interview, discours) en extraits. Deux fonctions indépendantes :

1. **Trouver les extraits** (`ClipFinder`) à partir de la transcription seule.
2. **Recadrer** la vidéo en 9:16 (`resize`) en suivant la personne qui parle
   (diarisation Pyannote + détection de visage).

La documentation amont insiste : *« designed for audio-centric, narrative-based
videos »*. Ce n'est pas un outil de gaming : ni le chat, ni le mouvement, ni les
pics de volume ne sont regardés.

## 2. L'algorithme de découpage

### 2.1 TextTiling (Hearst, 1997)

`clipsai/clip/texttiler.py` :

| Étape | Détail |
|---|---|
| Unités | les **phrases** de la transcription (`get_sentence_info`) |
| Vecteurs | `all-roberta-large-v1` (sentence-transformers), 1024 dimensions |
| Score de trou | cosinus entre la moyenne des *k* phrases à gauche et des *k* à droite |
| Lissage | moyenne glissante (largeur 3, bords reflétés) |
| Profondeur | pour chaque trou : écart aux deux pics qui l'encadrent |
| Frontière | profondeur > moyenne + écart-type (« high »), et creux local |
| Paramètres | `k ∈ {5, 7}` (< 3 min), `{11, 17}` (3+ min), `{37, 53, 73, 97}` (10+ min) |

### 2.2 Fusion hiérarchique (`clipfinder.py`)

`find_clips` empile les échelles : à chaque passe on tile, on fusionne les
phrases entre deux frontières en « super-extraits », on garde ceux dont la durée
tombe dans `[min_clip_duration, max_clip_duration]`, puis on recommence sur les
super-extraits. Les doublons sont écartés quand
`|Δstart| + |Δend| < 15 s`. Réglages par défaut : 15 s à 900 s.

Conséquence utile : les extraits **commencent et finissent sur une frontière de
phrase**, donc sur une idée complète. C'est exactement ce qui manque à notre
`heuristic_proposals`, qui découpe par fenêtre glissante de durée fixe.

## 3. Ce que ClipsAI coûte

| Dépendance | Poids | Verdict ici |
|---|---|---|
| `whisperx` | ~2 Go (torch + pyannote) | refusé : `faster-whisper` fait déjà le travail |
| `sentence-transformers` + `all-roberta-large-v1` | ~1,4 Go de modèle | refusé : 1,4 Go pour 30 s d'analyse |
| `pyannote` (diarisation) | jeton Hugging Face + conditions d'accès | refusé : pas de compte, pas de CUDA |
| `nltk` + `libmagic` | légers | inutiles pour notre usage |

Sur un poste CPU sans CUDA, installer la chaîne complète pour **un seul**
découpage revient à multiplier par dix le poids du projet.

## 4. Ce qui a été intégré

`clipagent/narrative.py` — portage **sans dépendance** de l'algorithme :

| Amont | Local | Écart assumé |
|---|---|---|
| Phrases via WhisperX | `split_sentences` (ponctuation, pause > 1,1 s, 240 car.) | mêmes phrases, source plus légère |
| Embeddings Roberta | `vector` : sac de mots, stopwords retirés, norme L2 | pas de sémantique profonde, mais zéro modèle |
| `gap_scores` | identique | — |
| `smooth` (SciPy cookbook) | réécrit en Python pur, bords reflétés | mêmes valeurs à 1e-12 |
| `depth_scores`, `boundaries` | identiques, `statistics` au lieu de torch | — |
| Fusion multi-échelles | `find_clips`, `k ∈ {5, 7}` | plafonné à 6 passes |
| Doublons < 15 s | `_is_duplicate` | — |

Deux ajouts nécessaires, absents de l'amont :

1. **La pause comme signal.** Des vecteurs lexicaux donnent 0 de similarité
   entre deux blocs sans mot commun, donc *aucun* creux et *aucune* frontière.
   `cohesion_scores` retranche une pénalité proportionnelle au silence entre
   deux phrases — le meilleur marqueur oral d'un changement de sujet.
2. **Cascade de seuils.** Si le seuil « high » ne détecte rien, on réessaie en
   « average » puis « low » au lieu de tout fusionner en un bloc. Sur de vraies
   transcriptions le premier seuil suffit presque toujours ; la cascade évite
   le cas dégénéré « un seul extrait de 40 minutes ».

Le tout est **pur** (aucun réseau, aucun binaire) et couvert par
`tests/test_narrative.py` (15 tests).

## 5. Branchement dans le pipeline

Nouveau réglage `selection` (`--selection`, `CLIPAGENT_SELECTION`) :

| Valeur | Comportement |
|---|---|
| `auto` (défaut) | LLM si `OPENAI_API_KEY`, sinon narratif, sinon heuristique |
| `llm` | agent uniquement (repli narratif si l'agent échoue) |
| `narrative` | TextTiling uniquement |
| `heuristic` | ancien repli (fenêtre glissante) — conservé pour comparer |

`plan.mode` vaut désormais `llm`, `narrative`, `heuristic` ou `visuel`. Le reste
du pipeline (validation `selection.py`, rendu, rapport) est inchangé : les
propositions narratives passent par les mêmes garde-fous (bornes, durées,
recouvrement, diversité).

## 6. Ce qui n'a pas été repris

- **Le recadrage 9:16** (`resizer.py`, 40 Ko) : ClipsAI recadre en suivant
  l'orateur via diarisation. Notre `facecam.py` (YuNet + mobilité) fait déjà
  cela sans Pyannote, et la version navigateur a son propre cadrage.
- **La diarisation** : le mode « qui parle » n'a pas de sens pour du gameplay.
- **WhisperX** : l'alignement mot à mot est déjà fourni par `faster-whisper`
  (`word_timestamps=True`), et le mode navigateur a ses propres sous-titres.

## 7. Verdict

ClipsAI apporte une idée, pas une brique : **découper sur des frontières de
phrase issues des changements de sujet**, plutôt que sur des fenêtres de durée
fixe. Cette idée est maintenant dans l'agent, pour quelques millisecondes de
calcul et zéro dépendance — le reste du dépôt (modèles, recadrage, diarisation)
aurait doublé le poids du projet sans rien apporter au clipping de gameplay.

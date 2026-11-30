# clipagent — version finale

Document de référence de l'agent livré : ce qu'il fait, comment il décide, ce
qu'il garantit et ce qu'il ne fait pas. Les détails d'installation restent dans
`README.md` ; les conventions de développement dans `AGENTS.md`.

## 1. Promesse

À partir d'une VOD longue (Kick, YouTube, Twitch) ou d'un fichier local,
produire des **extraits verticaux 9:16 sous-titrés, avec accroche et face cam**,
prêts à publier — **sans jamais publier automatiquement**.

Trois points non négociables :

1. **Le LLM propose, le code valide.** Aucune borne, durée ou déduplication ne
   dépend d'un modèle : tout passe par `clipagent/selection.py`, couvert par des
   tests.
2. **Ça marche sans réseau et sans clé API.** Mode navigateur (la VOD n'est
   jamais téléchargée), Whisper local, et deux sélections sans LLM.
3. **Rien n'est perdu.** Toute panne d'un composant optionnel (LLM, Whisper,
   ffmpeg système, ffprobe, CUDA) dégrade le résultat, jamais le pipeline.

## 2. Architecture finale

```text
                    ┌────────────────────────────────────────────┐
  VOD / fichier ───▶│ 1. COLLECTE                                │
                    │  · navigateur  (Edge/Chrome, storyboard)   │
                    │  · téléchargement ciblé (yt-dlp, sections) │
                    │  · fichier local + transcription           │
                    └───────────────┬────────────────────────────┘
                                    │ segments horodatés
                    ┌───────────────▼────────────────────────────┐
                    │ 2. SÉLECTION (4 stratégies, 1 interface)   │
                    │  · llm        agent OpenAI + outils        │
                    │  · narrative  TextTiling (ClipsAI)         │
                    │  · heuristic  densité de mots              │
                    │  · visuel     mouvement (vidéo muette)     │
                    └───────────────┬────────────────────────────┘
                                    │ ClipProposal[]
                    ┌───────────────▼────────────────────────────┐
                    │ 3. VALIDATION PURE (jamais le LLM)         │
                    │  bornes · durées · recouvrement · doublons │
                    │  ancrage hook · diversité des sujets       │
                    └───────────────┬────────────────────────────┘
                                    │ Clip[]
                    ┌───────────────▼────────────────────────────┐
                    │ 4. RENDU                                   │
                    │  coupe · recadrage 9:16 · ASS (2 styles)   │
                    │  face cam · netteté · concat best-of       │
                    └───────────────┬────────────────────────────┘
                                    │
                    ┌───────────────▼────────────────────────────┐
                    │ 5. RAPPORT                                 │
                    │  clips_plan.json/.md · vignettes · best-of │
                    └────────────────────────────────────────────┘
```

### Modules (et leur frontière)

| Module | Rôle | Dépendances |
|---|---|---|
| `transcript.py` | SRT/VTT → segments, fenêtrage | stdlib |
| `selection.py` | validation + heuristique | stdlib (**pur**) |
| `narrative.py` | TextTiling, fusion multi-échelles | stdlib (**pur**) |
| `scoring.py` | classement des fenêtres (mouvement, chat) | stdlib |
| `chat.py` | chat replay Kick → densité | stdlib |
| `ffmpeg.py` | construction des commandes (`build_*`) | stdlib |
| `facecam.py` | détection visage YuNet, mobilité | cv2 (différé) |
| `pipeline.py` | plan → rendu → rapport | ffmpeg |
| `llm.py` | agent OpenAI Agents SDK + outils | agents (différé) |
| `browser*.py` | collecte sans téléchargement | playwright (différé) |
| `api/` + `web/` | service HTTP + interface | fastapi (extra) |

Règle constante : **ce qui décide est pur, ce qui exécute est différé**.

## 3. Les quatre sélections

| Mode | Quand | Ce qu'il regarde | Coût |
|---|---|---|---|
| `llm` | clé API disponible | transcription + chat + consigne | 1 appel LLM |
| `narrative` | sans clé (défaut `auto`) | changements de sujet + pauses | millisecondes |
| `heuristic` | comparaison, secours | densité de mots, signaux d'accroche | négligeable |
| `visuel` | vidéo sans parole | mouvement de l'image | ffmpeg |

`auto` enchaîne : LLM si clé, sinon narratif, sinon heuristique. Le mode retenu
est écrit dans le rapport (`mode:`), donc vérifiable.

### Découpage narratif (TextTiling, d'après ClipsAI)

1. phrases reconstruites (ponctuation, pause > 1,1 s, 240 caractères) ;
2. vecteurs lexicaux (stopwords retirés, norme L2) ;
3. cohésion entre blocs de *k* phrases, corrigée par la pause ;
4. profondeur des creux → frontières de sujet ;
5. fusion hiérarchique (k = 5 puis 7) jusqu'à la fenêtre `[min, max]` ;
6. doublons écartés à moins de 15 s.

Garantie : **un extrait commence et finit sur une fin de phrase**, jamais au
milieu d'une idée. C'est la différence avec une fenêtre glissante de durée fixe.

Analyse complète et écarts assumés : `docs/clipsai-analyse.md`.

## 4. Ce que la validation garantit

| Contrôle | Règle |
|---|---|
| Bornes | recalées sur les fins de phrases de la transcription |
| Durée | forcée dans `[min_clip, max_clip]` |
| Recouvrement | deux extraits ne se chevauchent pas de plus de 35 % |
| Doublons | titres trop proches écartés (diversité des sujets) |
| Ancrage | le début est déplacé vers la première phrase « accrocheuse » |
| Volume | limité à `num_clips` |
| Hors bornes | jamais avant 0, jamais après la fin du média |

Ces règles vivent dans `clipagent/selection.py` et sont testées une par une.

## 5. Rendu et habillage

- **Styles** : `default`, `tiktok`, `hype`, `podcast`, `clean`, `reels`,
  `arabic` (RTL). Chaque style porte ses couleurs, sa police et sa position de
  sous-titres.
- **Sous-titres** : ASS généré, deux référentiels de temps (`absolute` pour une
  source complète, relatif pour un fragment) — jamais mélangés.
- **Accroche** : 3 premières secondes, nettoyée et découpée (`hooks.py`).
- **Face cam** : visage détecté (YuNet), mobilité mesurée, incrusté en bas.
- **Qualité** : libx264, CRF 18, preset medium, `+faststart`, audio normalisé.
- **Best-of** : concaténation optionnelle des extraits retenus.

## 6. Trois façons d'utiliser l'agent

```powershell
# 1. ligne de commande — analyse + rendu
clipagent run --video v.mp4 --transcript v.srt --style tiktok --num-clips 5

# 2. navigateur — VOD de plusieurs heures sans la télécharger
clipagent browse --url <vOD> --style tiktok

# 3. service HTTP + interface web
clipagent-server            # http://127.0.0.1:8765
```

Sans clé API, la commande 1 et la commande 2 fonctionnent quand même : la
sélection bascule en `narrative`.

## 7. Intégrations externes

| Dépôt | Ce qui est utilisé | Où |
|---|---|---|
| **gtavi-claudecode** (MIT) | plugin GTA 6 : moments, rendu 1080x1920, contrôle | `integrations/gtavi/` + `scripts/gta6.py` |
| **ClipsAI** (MIT) | algorithme TextTiling + fusion hiérarchique | `integrations/clipsai/` (référence) → `clipagent/narrative.py` |

Les deux copies sont datées (commit + licence). Pour GTA 6, le code amont est
exécuté via un pont ; pour ClipsAI, seul l'algorithme est repris — les 3 Go de
dépendances (torch, whisperx, pyannote, roberta) n'apporteraient rien au
clipping de gameplay.

## 8. Garanties d'exploitation

- **Aucune publication automatique** : le crédit du créateur est dans chaque
  légende produite par le pont GTA 6.
- **Aucune perte de tâche** dans l'interface : les jobs sont annulables, suivis
  en SSE, et les artefacts restent sur disque (mais la file est en mémoire).
- **Aucun binaire système requis** : ffmpeg via `imageio-ffmpeg`, `ffprobe`
  reconstruit via PyAV.
- **Aucun appel réseau caché** en mode local : Whisper, détection de visage et
  découpage sont hors ligne.

## 9. Limites connues (assumées)

| Limite | Conséquence |
|---|---|
| Pas de diarisation | les extraits « qui parle » de ClipsAI ne sont pas repris |
| Vecteurs lexicaux | un changement de sujet sans mot commun ni pause est manqué |
| Whisper CPU | ~20× le temps réel (13 min d'audio ≈ 4 min 20) |
| Heatmap « most replayed » | souvent absente : ce signal ne pèse presque rien |
| Jobs en mémoire | un redémarrage du serveur les perd |
| Face cam | une seule personne, pas d'identification |

## 10. État de livraison

- **205 tests** verts, dont 15 pour le découpage narratif et 15 pour le style
  GTA 6, sans réseau ni binaire externe.
- Deux jeux de clips livrés dans `output/gta6/` : la version TmarTn2
  (`clips-gta6/`, 5 extraits) et la série IShowSpeed « final mission »
  (`clips-speed/`, 3 extraits tirés de la VOD officielle).
- Documentation : `README.md` (usage), `AGENTS.md` (conventions),
  `docs/gtavi-claudecode-analyse.md`, `docs/gta6-style.md`,
  `docs/sources-gta6.md` (choisir et vérifier une source),
  `docs/clipsai-analyse.md`, ce document.

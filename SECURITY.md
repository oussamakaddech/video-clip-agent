# Politique de sécurité

## Versions supportées

| Version | Supportée |
|---|---|
| `0.1.x` | ✅ |

## Signaler une vulnérabilité

Merci de **ne pas ouvrir d'issue publique** pour une faille de sécurité.

Utilisez l'onglet **Security → Report a vulnerability** du dépôt GitHub
(rapport privé), ou contactez le mainteneur [@oussamakaddech](https://github.com/oussamakaddech)
en privé. Indiquez :

- la version concernée et le composant ;
- les étapes de reproduction ou une preuve de concept ;
- l'impact estimé.

Vous recevrez un accusé de réception sous 72 h ; une correction et une
divulgation coordonnée seront publiées dès que possible.

## Bonnes pratiques pour les utilisateurs

- **Ne committez jamais `.env`** ni vos clés API, jetons OAuth (`output/youtube/token.json`,
  `client_secrets.json`) ou cookies de navigateur. Ils sont ignorés par
  `.gitignore`.
- Le serveur web (`clipagent-server`) écoute par défaut sur `127.0.0.1:8765` :
  ne l'exposez pas sur Internet sans ajouter d'authentification et de TLS.
- Utilisez un modèle Whisper local en cas de contenu sensible : rien ne sort de
  la machine.
- Vérifiez les droits d'utilisation des vidéos sources avant de publier un
  extrait ; clipagent ne publie jamais automatiquement.

# Installation

## Prérequis

- Une caméra qui fournit un flux **RTSP** (testé avec une Sonoff CAM-S2 en 1080p).
- Un serveur avec Docker et Docker Compose, qui peut joindre la caméra. Ici, un VPS relié à la maison par Tailscale.
- Facultatif : une clé [Google AI Studio](https://aistudio.google.com) pour la reconnaissance.

## Joindre la caméra depuis un serveur distant

Sans port ouvert sur Internet, le plus simple est un VPN maillé :

1. Sur un appareil toujours allumé de la maison, annoncer une route vers **l'adresse de la caméra seulement** (masque `/32`).
2. Approuver cette route dans la console Tailscale.
3. Sur le serveur, accepter les routes : `tailscale set --accept-routes=true`.

Conséquences à connaître : la vidéo sort en continu de la maison (chiffrée), et une coupure d'Internet arrête la détection.

## Variables

Copier `.env.example` en `.env`, ou saisir les valeurs dans l'outil de déploiement.

| Variable | Obligatoire | Rôle |
|---|---|---|
| `CAMERA_RTSP_URL` | oui | Adresse RTSP complète, identifiants compris |
| `WEB_PASSWORD` | oui | Mot de passe de la page, 12 caractères minimum. Sans lui, la page reste fermée. |
| `BIND_ADDRESS` | non | Adresse d'écoute de la page et de Grocy, `127.0.0.1` par défaut |
| `GEMINI_API_KEY` | non | Active la reconnaissance. Vide : aucune image ne quitte le serveur. |
| `GEMINI_MODEL` | non | Modèle principal, `gemini-3.5-flash-lite` par défaut |
| `MAX_ANALYSES_PER_DAY` | non | Plafond quotidien, 100 par défaut |
| `MOTION_THRESHOLD` | non | Part de la zone qui doit bouger, 0.04 par défaut |
| `MIN_PEAK_MOTION` | non | Pic de mouvement minimal pour garder une ouverture, 0.3 par défaut. En dessous, le déclenchement est ignoré. |
| `MAX_SESSION_SECONDS` | non | Durée maximale d'une ouverture (filet de sécurité), 30 s par défaut |
| `MAX_FRAMES` | non | Images gardées au plus par ouverture, 16 par défaut |
| `ACTION_FPS` | non | Images candidates par seconde pendant une ouverture, 2 par défaut |
| `REST_THRESHOLD` | non | Ressemblance à l'image de repos au-dessus de laquelle la porte est « fermée », 0.97 par défaut |
| `REST_CONFIRM_SECONDS` | non | Durée de « porte fermée » pour clore une ouverture, 1.5 s par défaut |
| `REFERENCE_CALM_SECONDS` | non | Calme avant rafraîchissement de l'image de repos, 30 s par défaut |
| `RETENTION_DAYS`, `MAX_STORAGE_MB` | non | Conservation des images, 14 jours et 2000 Mo par défaut |

**Deux pièges :**
- Mettre les valeurs **entre apostrophes**. Certains outils, comme Dokploy, coupent une valeur au premier `#`.
- Dans l'adresse RTSP, encoder les caractères spéciaux du mot de passe : `@` devient `%40`, `#` devient `%23`.

## Déployer

```bash
docker compose up -d --build
```

La page écoute sur le port 8100, lié par défaut à `127.0.0.1` (accès local seulement). Pour un accès distant par Tailscale, définir `BIND_ADDRESS` avec l'adresse Tailscale du serveur — sans jamais mettre `0.0.0.0`, afin de ne pas publier la page sur Internet.

Grocy se déploie à part : `docker compose --env-file .env -f grocy/docker-compose.yml up -d` (sans `--env-file`, la valeur de `BIND_ADDRESS` n'est pas lue), puis changer immédiatement le mot de passe `admin` d'origine.

## Mettre à jour et revenir en arrière

Sans déploiement automatique, une mise à jour se fait en relançant `docker compose up -d --build` sur la version voulue. Pour revenir en arrière, redéployer un commit précédent : les données restent dans le volume `fridge-data`.

Pour couper l'accès à la caméra, retirer la route dans la console Tailscale.

## Sauvegarde

Les images ne sont pas sauvegardées : elles sont temporaires par conception. La base Grocy, elle, doit l'être. Une copie SQLite cohérente (`sqlite3` `.backup`) envoyée chaque jour vers un stockage externe suffit.

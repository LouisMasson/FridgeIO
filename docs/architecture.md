# Architecture

## Vue d'ensemble

```
MAISON                                   SERVEUR (Docker Compose)
Caméra RTSP au-dessus de la porte        go2rtc : seule connexion à la caméra
  │ réseau local                           │ réseau Docker interne, sans port publié
Passerelle VPN vers la seule      ───►   capture : mouvement, tampon, images nettes
adresse de la caméra                       │ volume partagé /data
                                         vision : envoi à Gemini, réponse validée
                                         web    : page de réglage et de vérification
                                         Grocy  : stock (pile séparée, pas encore relié)
```

Le serveur et la maison sont reliés par un VPN maillé ([Tailscale](https://tailscale.com)). Un appareil de la maison annonce une route vers **la seule adresse de la caméra**, pas vers tout le réseau local. Aucun port n'est ouvert sur Internet.

## Les briques

| Service | Rôle | Détail |
|---|---|---|
| `go2rtc` | Relais vidéo | Lit la caméra une seule fois et redistribue le flux en RTSP sur le réseau interne. Son API et son interface web sont désactivées. |
| `capture` | Détection | Analyse 8 images par seconde, garde 5 secondes d'avance en mémoire, enregistre une ouverture quand plus de 4 % de la zone bouge pendant au moins 0,4 seconde. |
| `vision` | Reconnaissance | Envoie les images à Gemini, valide la réponse et l'enregistre. N'écrit jamais dans le stock. |
| `web` | Page | Tracé de la zone, photos, réponses, verdicts et scores, derrière un mot de passe. |
| `grocy` | Stock | Base du stock, déployée à part. L'écriture automatique viendra en phase 3. |

Les services ne communiquent que par des fichiers dans un volume partagé : `roi.json` (la zone), `status.json` (l'état du flux), puis un dossier par ouverture avec `session.json`, les images, `vision.json` et `label.json`. Chaque fichier est écrit de façon atomique.

## Parcours d'une ouverture

1. **Détection.** `capture` compare chaque image à la précédente, dans la zone seulement. Si plus de 4 % de la zone change pendant au moins 0,4 seconde, une ouverture commence, avec les 5 secondes qui précèdent.
2. **Fin.** L'ouverture se termine quand la zone ressemble de nouveau à la porte fermée pendant 1,5 seconde, ou au bout de 30 secondes par sécurité. La comparaison se fait avec une image de repos, mise à jour seulement après 30 secondes de calme. Si le pic de mouvement reste sous 30 %, rien n'est gardé.
3. **Tri.** L'image la plus nette de chaque demi-seconde est retenue, puis 16 au plus sont gardées : surtout les moments de mouvement, quelques moments calmes, et toujours la scène avant et après. Les autres sont jetées.
4. **Reconnaissance.** `vision` envoie ces images à Gemini avec un schéma JSON imposé : produit, marque, variante, quantité, sens, confiance et image la plus utile.
5. **Validation.** La réponse est relue avant d'être enregistrée : types, bornes et longueur des champs. La réponse brute est conservée pour l'analyse.
6. **Vérification.** Sur la page, on juge chaque réponse. Les scores sont calculés à partir de ces verdicts.

## Choix techniques

- **Indépendance vis-à-vis de la caméra.** Le code ne connaît qu'une adresse RTSP. Changer pour une caméra plus résolue ne demande aucune modification.
- **Indépendance vis-à-vis du modèle.** Gemini est derrière une interface `VisionProvider`, que d'autres modèles peuvent implémenter.
- **Robustesse face aux saturations.** Si le modèle principal (`gemini-3.5-flash-lite`) échoue ou dépasse 30 secondes, la même demande part vers `gemini-3.1-flash-lite`, puis `gemini-3.8-flash`. Chaque ouverture a droit à 5 essais.
- **Plafonds.** 100 analyses par jour au plus ; images effacées après 14 jours ou au-delà d'environ 2 Go.
- **Simplicité.** Python 3.12, OpenCV, FastAPI, httpx. Pas de base de données ni de file de messages pour le POC.

## Ressources mesurées

En 1080p, sur un serveur à 6 cœurs : environ 0,4 cœur et 100 Mo de mémoire pour `capture`, quelques pour cent d'un cœur pour `go2rtc`.

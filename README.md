# FridgeIO

Suit ce qui entre et sort du frigo : caméra, détection d'ouverture, reconnaissance Gemini, puis stock dans Grocy. Voir `ROADMAP.md` pour les phases.

## Adresses (Tailscale uniquement)

| Service | Adresse |
|---|---|
| Page de réglage | http://100.81.164.47:8100 (identifiant libre, mot de passe `WEB_PASSWORD`) |
| Grocy | http://100.81.164.47:8101 |

## Mise en service

1. Dokploy → projet FridgeIO → `fridge-vision` → Environment : remplir les valeurs décrites dans `.env.example`, enregistrer, puis Deploy.
2. Ouvrir la page de réglage et tracer la zone autour de l'ouverture du frigo.
3. Ouvrir le frigo 20 fois avec un produit à la fois. Pour chaque ouverture, dire si la marque est lisible, puis juger la réponse de Gemini avec les boutons « Juste » et « Faux ».
4. Grocy : changer tout de suite le mot de passe d'origine du compte `admin`.

Objectifs : au moins 90 % des ouvertures détectées et 15 marques lisibles sur 20 (phase 1), puis 80 % de produits, 60 % de marques et 85 % de sens corrects (phase 2).

## Fonctionnement

- `capture` lit le flux relayé par go2rtc, détecte le mouvement dans la zone et garde 8 images par ouverture.
- `vision` envoie à Google les images des ouvertures de moins d'une heure, 100 analyses par jour au plus. Si le modèle principal est saturé, deux modèles de secours prennent le relais. Sans `GEMINI_API_KEY`, rien n'est envoyé.
- `web` affiche les ouvertures, les réponses de Gemini et les scores.
- Rien n'est écrit automatiquement dans Grocy pendant le POC.
- Images : effacées après 14 jours ou au-delà d'environ 2 Go. Non sauvegardées. Grocy est sauvegardé chaque jour à 5 h sur Backblaze.

Détail des scores, dans le conteneur `vision` : `python -m fridge_vision.eval` (`--rerun` renvoie à Gemini les ouvertures notées).

## Déploiement et retour arrière

Pas de déploiement automatique : après une fusion, lancer Deploy dans Dokploy. Pour revenir en arrière, déployer un commit précédent. Pour couper l'accès à la caméra, retirer la route dans la console Tailscale.

## Développement

`uv sync` puis `uv run pytest -q`.

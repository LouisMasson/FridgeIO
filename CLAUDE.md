# CLAUDE.md — FridgeIO

## Contexte
Ce service suit les entrées et sorties de produits du frigo. Une caméra RTSP est placée au-dessus de la porte : Sonoff CAM-S2 pour les tests, interchangeable ensuite. Le code ne dépend que d'une URL RTSP, jamais d'un modèle de caméra. Les images sont analysées par Gemini, et le stock sera tenu dans Grocy.

À lire avant d'agir : `ROADMAP.md` (phases et critères de sortie), puis `docs/` (architecture, installation, utilisation, résultats, vie privée). Avance phase par phase.

## Environnement
- **Serveur** : un VPS héberge tout, déployé avec Docker Compose (Dokploy). Accès par Tailscale uniquement, aucun port public.
- **Poste de développement** : développement et tests `pytest` seulement, aucun service.
- **Caméra** : sur le réseau local, lue une seule fois par go2rtc. Le serveur la joint par une route Tailscale limitée à sa seule adresse.
- **Déploiement** : pas de déploiement automatique. Après une fusion, il faut redéployer.

## Règles infra
- Ne déploie rien et ne modifie aucun environnement de déploiement sans validation explicite. Pour chaque changement, présente : quoi, pourquoi, risques, retour arrière.
- Ne touche ni au SSH, ni au pare-feu, ni au DNS.

## Règles
- Propose un plan avant de coder chaque phase, et attends la validation.
- Secrets uniquement dans l'environnement. `.env.example` est versionné sans valeurs réelles, `.env` jamais.
- Ne logge jamais l'URL de la caméra : elle contient un mot de passe.
- Gemini est derrière une interface `VisionProvider`, pour pouvoir changer de modèle.
- Garde pour chaque ouverture : images, réponse brute du modèle, décision prise.
- N'écris jamais dans Grocy si la confiance est sous le seuil. Passe par une confirmation à la place.
- Ajoute des tests sur la logique métier. Les appels API sont simulés.
- Mets à jour `docs/resultats.md` après chaque série d'essais.

## Commandes
- `uv run pytest -q`
- `docker compose up -d --build`
- `python -m fridge_vision.eval` dans le conteneur `vision` (`--rerun` renvoie les ouvertures notées à Gemini)

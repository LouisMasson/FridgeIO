# FridgeIO

**Savoir ce qu'il y a dans le frigo sans rien scanner.** Une caméra au-dessus de la porte filme les produits qui entrent et sortent, Gemini reconnaît le produit et sa marque, et le stock est tenu dans [Grocy](https://grocy.info).

> **Statut : preuve de concept.** La capture et la reconnaissance fonctionnent et ont été mesurées sur un banc d'essai, hors cuisine. Le lien avec Grocy est codé et testé avec un Grocy simulé ; les essais devant un vrai frigo sont en cours. Voir [les résultats](docs/resultats.md).

## Aperçu sur mobile

| À valider | Mon frigo | Historique |
|:---:|:---:|:---:|
| [![Entrée de lait proposée, de deux à trois briques](docs/screenshots/validation.png)](docs/screenshots/validation.png) | [![Neuf produits sur trois étagères avec leurs quantités](docs/screenshots/frigo.png)](docs/screenshots/frigo.png) | [![Entrées et sorties par jour avec possibilité d’annuler](docs/screenshots/historique.png)](docs/screenshots/historique.png) |

Ces captures utilisent des données fictives. Une illustration remplace la photo de la caméra. [Voir aussi les écrans en mode sombre](docs/utilisation.md#mode-sombre).

## Du passage au stock

```
Caméra RTSP ──► go2rtc ──► capture ─────────► 16 images ──► Gemini ──────────────► page de vérification
(maison)        (relais)   (mouvement dans      par          (produit, marque,       └─► Grocy, après validation
                            une zone tracée)    ouverture     variante, sens)
```

## Ce qui marche aujourd'hui

- Détection d'une ouverture par mouvement dans une zone tracée sur l'image.
- Sélection de 16 images nettes au plus, surtout pendant le mouvement, avec la scène avant et après.
- Reconnaissance du produit, de la marque, de la variante et du sens par Gemini, avec deux modèles de secours.
- Page web protégée par mot de passe : tracé de la zone, photos, réponses de Gemini, boutons « Juste / Faux » et scores.
- Page du frigo, pensée pour le téléphone : passages à valider, contenu par groupe avec marques et quantités, historique annulable.
- Stock tenu dans Grocy : un nouveau produit de marque connue est ajouté seul, les autres entrées attendent une validation humaine ; un produit sorti et pas revenu est retiré après un délai, et cela s'annule.
- Aucune image envoyée à Google tant qu'aucune clé n'est fournie, et effacement automatique des images.

## Documentation

| Page | Contenu |
|---|---|
| [Architecture](docs/architecture.md) | Les briques, le parcours d'une image, les choix techniques |
| [Installation](docs/installation.md) | Prérequis, variables, déploiement avec Docker Compose |
| [Utilisation](docs/utilisation.md) | Tracer la zone, faire les essais, lire les scores |
| [Résultats](docs/resultats.md) | Journal des essais, mesures et problèmes rencontrés |
| [Vie privée et sécurité](docs/vie-privee-et-securite.md) | Ce qui est filmé, envoyé, conservé et exposé |
| [Feuille de route](ROADMAP.md) | Phases, critères de réussite et prochaines étapes |

## Démarrage rapide

```bash
cp .env.example .env   # puis remplir l'adresse RTSP et le mot de passe de la page
docker compose up -d --build
```

La page écoute par défaut sur `127.0.0.1` (accès local seulement). Pour un accès distant — par exemple par Tailscale — définir `BIND_ADDRESS` avec l'adresse du serveur. Détails dans le [guide d'installation](docs/installation.md).

## Développement

Python 3.12 et [uv](https://docs.astral.sh/uv/) :

```bash
uv sync
uv run pytest -q
```

Le code vit dans `fridge_vision/` : `capture.py` et `session.py` (flux, détection, tri), `vision.py` (Gemini), `stock.py` (Grocy), `brands.py` (marques), `web.py` et `static/` (pages), `eval.py` (scores).

## Licence

[MIT](LICENSE). Pour contribuer, voir [CONTRIBUTING.md](CONTRIBUTING.md).

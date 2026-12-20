# Architecture

## Vue d'ensemble

```
MAISON                                   SERVEUR (Docker Compose)
Caméra RTSP au-dessus de la porte        go2rtc : seule connexion à la caméra
  │ réseau local                           │ réseau Docker interne, sans port publié
Passerelle VPN vers la seule      ───►   capture : mouvement, tampon, images nettes
adresse de la caméra                       │ volume partagé /data
                                         vision : envoi à Gemini, réponse validée
                                         web    : page du frigo et page d'essais
                                           │ API, après validation humaine
                                         Grocy  : stock (pile séparée)
```

Le serveur et la maison sont reliés par un VPN maillé ([Tailscale](https://tailscale.com)). Un appareil de la maison annonce une route vers **la seule adresse de la caméra**, pas vers tout le réseau local. Aucun port n'est ouvert sur Internet.

## Les briques

| Service | Rôle | Détail |
|---|---|---|
| `go2rtc` | Relais vidéo | Lit la caméra une seule fois et redistribue le flux en RTSP sur le réseau interne. Son API et son interface web sont désactivées. |
| `capture` | Détection | Analyse 8 images par seconde, garde 5 secondes d'avance en mémoire, enregistre une ouverture quand plus de 4 % de la zone bouge pendant au moins 0,4 seconde. |
| `vision` | Reconnaissance | Envoie les images à Gemini, valide la réponse et l'enregistre. N'écrit jamais dans le stock. |
| `web` | Pages | Le frigo (`/`) et les essais (`/essais` : zone, photos, verdicts, scores), derrière un mot de passe. Seul service relié à Grocy. |
| `grocy` | Stock | Base du stock, déployée à part. Aucune écriture automatique : chaque mouvement est validé sur la page. |

Les services ne communiquent que par des fichiers dans un volume partagé : `roi.json` (la zone), `status.json` (l'état du flux), `capture.json` (la pause), `stock.json` (les décisions et les mouvements), puis un dossier par ouverture avec `session.json`, les images, `vision.json` et `label.json`. Chaque fichier est écrit de façon atomique.

## Parcours d'une ouverture

1. **Détection.** `capture` compare chaque image à la précédente, dans la zone seulement. Si plus de 4 % de la zone change pendant au moins 0,4 seconde, une ouverture commence, avec les 5 secondes qui précèdent.
2. **Fin.** L'ouverture se termine quand la zone ressemble de nouveau à la porte fermée pendant 1,5 seconde, ou au bout de 30 secondes par sécurité. La comparaison se fait avec une image de repos, mise à jour seulement après 30 secondes de calme. Si le pic de mouvement reste sous 30 %, rien n'est gardé.
3. **Tri.** L'image la plus nette de chaque demi-seconde est retenue, puis 16 au plus sont gardées : surtout les moments de mouvement, quelques moments calmes, et toujours la scène avant et après. Les autres sont jetées.
4. **Reconnaissance.** `vision` envoie ces images à Gemini avec un schéma JSON imposé : produit, marque, variante, groupe, quantité, sens, confiance et image la plus utile.
5. **Validation.** La réponse est relue avant d'être enregistrée : types, bornes et longueur des champs. La réponse brute est conservée pour l'analyse.
6. **Décision.** Le passage attend sur la page du frigo. Une fois validé, corrigé si besoin, il devient une entrée ou une sortie dans Grocy.
7. **Essais.** Sur la page d'essais, on juge chaque réponse. Les scores sont calculés à partir de ces verdicts.

## Lien avec Grocy

- **Grocy fait foi** pour les produits et les quantités. FridgeIO garde seulement les décisions et les mouvements faits depuis sa page.
- **Marque.** Grocy n'a pas de champ marque et impose des noms uniques. Le produit s'appelle donc « Lait (Marque) » dans Grocy, et la marque est aussi écrite dans un champ personnalisé `brand`, créé au premier usage.
- **Correspondance.** Nom et marque sont comparés sans casse, accents ni espaces en trop. Pas de rapprochement flou : en cas d'écart, on corrige à la main.
- **Pas de double compte.** Un passage ne peut être validé qu'une fois. Si la réponse de Grocy se perd, son journal est relu pour savoir si le mouvement a eu lieu avant d'en permettre un autre.
- **Annuler** crée le mouvement inverse. L'annulation propre à Grocy supprime le lot entier, et Grocy fusionne les ajouts identiques du même jour : elle pourrait retirer plus que prévu.
- **Produit sorti.** Un produit du stock vu en train de sortir n'est retiré qu'après un délai (2 h par défaut, réglable). S'il est revu avant, le stock ne change pas. Le retrait automatique n'a lieu que si la confiance est d'au moins 0,85, si un seul produit du stock correspond, si la caméra a fonctionné tout du long et si toutes les ouvertures suivantes ont été analysées. Sinon, le passage attend une validation.
- **Sortie sans marque.** Elle est classée dans l'Historique sans rien demander et sans toucher au stock, sauf si elle est le retour d'un produit déjà sorti. On peut la reprendre pour la valider.
- **Nouveau produit.** Une entrée est ajoutée sans validation si la confiance est d'au moins 0,85, si la marque est connue et si rien de semblable (même type, même marque ou sans marque) n'est en stock. Elle attend une validation si une autre marque a été lue sur le même type de produit à moins de 10 minutes, ou si une ouverture voisine n'a pas été analysée. Un produit déjà en stock attend toujours : la caméra ne distingue pas un achat d'un retour.
- **Marques.** Une marque lue est comparée aux corrections déjà faites, puis à une liste de marques (`brands.py`), puis soumise à un modèle de décision d'OpenCode Go, qui choisit dans cette liste. Le stock existant n'est corrigé qu'après accord sur la page.
- **Péremption.** Non suivie : les produits sont créés sans date limite.
- **Passages concernés.** Seulement ceux qui suivent la mise en service du lien, pas les anciens essais.

## Choix techniques

- **Indépendance vis-à-vis de la caméra.** Le code ne connaît qu'une adresse RTSP. Changer pour une caméra plus résolue ne demande aucune modification.
- **Indépendance vis-à-vis du modèle.** Gemini est derrière une interface `VisionProvider`, que d'autres modèles peuvent implémenter.
- **Robustesse face aux saturations.** Si le modèle principal (`gemini-3.5-flash-lite`) échoue ou dépasse 30 secondes, la même demande part vers `gemini-3.1-flash-lite`, puis `gemini-3.8-flash`. Chaque ouverture a droit à 5 essais.
- **Plafonds.** 100 analyses par jour au plus ; images effacées après 14 jours ou au-delà d'environ 2 Go.
- **Simplicité.** Python 3.12, OpenCV, FastAPI, httpx. Pas de base de données ni de file de messages pour le POC.

## Ressources mesurées

En 1080p, sur un serveur à 6 cœurs : environ 0,4 cœur et 100 Mo de mémoire pour `capture`, quelques pour cent d'un cœur pour `go2rtc`.

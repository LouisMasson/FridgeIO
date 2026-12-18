# Résultats et journal des essais

Cette page garde la trace de ce qui a été mesuré, de ce qui a échoué et de ce qui a été corrigé. Elle sert de matière à un futur article.

## Objectifs

| Phase | Mesure | Objectif |
|---|---|---|
| 1, capture | Ouvertures détectées | au moins 90 % |
| 1, capture | Ouvertures avec une marque lisible à l'œil | au moins 15 sur 20 |
| 2, reconnaissance | Produits reconnus | au moins 80 % |
| 2, reconnaissance | Marques correctes | au moins 60 % |
| 2, reconnaissance | Sens correct | au moins 85 % |

## Journal

### 16 décembre 2026 · Déploiement

- La chaîne complète a d'abord été testée **sans la vraie caméra**, avec une mire vidéo 1080p générée par go2rtc : connexion, détection et enregistrement fonctionnaient, pour environ 0,4 cœur.
- Premier piège : dans go2rtc, une source de test s'écrit avec un suffixe `#video=h264`. Sans lui, le flux est vide.
- Deuxième piège, plus sournois : l'outil de déploiement coupait les valeurs au caractère `#`. Un mot de passe de caméra qui en contient un aurait échoué sans message. D'où les apostrophes autour de chaque valeur.

### 16 décembre 2026 · Premier essai sur banc, avec la vraie caméra

Banc d'essai dans une chambre, hors cuisine, avec 4 produits.

- La détection fonctionne dès le premier passage.
- La reconnaissance échoue presque toujours : le modèle prévu, `gemini-3.8-flash`, est saturé. Il renvoie des erreurs 503 ou met plus d'une minute, et même 17 à 27 secondes pour une simple image de test.
- Sur la même image de test, un autre modèle répond en 1,3 seconde.
- Découverte en route : le nom `gemini-2.5-flash` a été retiré par Google le 1er décembre 2026 et redirige vers `gemini-3.5-flash-lite`.
- Le quota gratuit de `gemini-3.8-flash` est de 20 demandes par jour, vite épuisé pendant les essais.

**Correction :** `gemini-3.5-flash-lite` par défaut, deux modèles de secours, 5 essais par ouverture et un délai de 30 secondes.

### 16 décembre 2026 · Série de mesure sur banc

Une quinzaine d'ouvertures notées à la main, avec des produits variés : épicerie, bouteilles, électronique en boîte.

| Mesure | Résultat |
|---|---|
| Produits identifiés | **13 sur 13** |
| Marques correctes | **au moins 10 sur 13**, 3 à vérifier |
| Sens | non mesurable hors frigo |
| Comparaison automatique mot à mot | 8 sur 13, trop stricte (« qualité d'air » contre « Aire quality ») |
| Ouvertures sans produit | au moins 5, sans aucun produit inventé |
| Ouverture avec des produits en trop | 1 (deux objets voisins ajoutés) |
| Temps de réponse de Gemini | 1 à 4 secondes |

Quelques réponses remarquables : un chocolat reconnu jusqu'à la variante exacte, une bouteille de vin reconnue avec son producteur et son appellation, une marque lue sur un flacon tenu de biais.

Ce qui a changé ensuite : la comparaison mot à mot comptait faux des réponses justes. D'où les boutons **Juste / Faux**, qui remplacent la saisie.

**Limites de cette série :** moins de 20 ouvertures, conditions faciles (boîtes bien lisibles, bonne lumière), aucun frigo, et ratés de détection non comptés.

## Prochaine mesure

Vingt ouvertures devant le vrai frigo, en alternant entrées et sorties : détection, lisibilité, produit, marque et **sens**. C'est elle qui décidera du passage à l'écriture dans le stock.

## Coût

Avec le quota gratuit de Google, les essais n'ont rien coûté. Au tarif payant, l'estimation est inférieure à un centime par ouverture (8 images en 1080p et une courte réponse), à confirmer sur une facture réelle.

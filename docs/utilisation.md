# Utilisation

## 1. Cadrer la caméra et tracer la zone

1. Fixer la caméra au-dessus de la porte du frigo, l'objectif vers le bas.
2. Ouvrir la page, avec n'importe quel identifiant et le mot de passe `WEB_PASSWORD`.
3. Cliquer sur **Actualiser l'image**, puis tracer un rectangle autour de l'ouverture et l'enregistrer.

Une zone serrée limite les déclenchements inutiles. Éviter d'y inclure une fenêtre, un écran ou un passage.

## 2. Faire les essais

- Un seul produit à la fois, étiquette tournée vers la caméra pendant 2 à 3 secondes.
- Refermer ensuite la porte : l'ouverture se termine quand la zone revient à l'état porte fermée, ou après la durée maximale par sécurité.
- Varier les produits : bouteilles, boîtes, sachets, pots, produits sans marque.

## 3. Juger les réponses

Sous chaque ouverture apparaissent les images retenues (16 au plus) et la réponse de Gemini.

| Question | Boutons | Effet sur les scores |
|---|---|---|
| Produit, Marque, Sens | **Juste** / **Faux** | Compté dans le score correspondant |
| « Un produit est passé ? » (si Gemini n'a rien trouvé) | **Oui, raté** | Compté comme produit faux |
| | **Non, rien** | Compté comme scan inutile, hors score |

« Juste » signifie : le bon produit, **sans produit en trop**. Ne pas répondre pour la marque si le produit n'en a pas, ni pour le sens s'il n'a pas de sens dans l'essai. Un second clic efface la réponse.

On peut aussi écrire le vrai produit, la marque et le sens dans la zone repliée. Les scores utilisent alors une comparaison mot à mot, plus stricte. Un verdict l'emporte toujours sur cette comparaison, mais seulement pour la réponse jugée : une nouvelle analyse l'annule.

## 4. Lire les scores

En haut de la liste, la page affiche les taux de produits, de marques et de sens corrects, comparés aux objectifs : 80 %, 60 % et 85 %.

Le détail s'obtient dans le conteneur `vision` :

```bash
python -m fridge_vision.eval           # écrit /data/eval/results.csv
python -m fridge_vision.eval --rerun   # renvoie les ouvertures notées à Gemini
```

`--rerun` envoie à nouveau des images à Google et consomme le quota quotidien.

## Arrêter

Pour ne plus rien filmer ni envoyer, arrêter la pile `fridge-vision` ou débrancher la caméra. Les ouvertures, les notes et la zone restent dans le volume de données.

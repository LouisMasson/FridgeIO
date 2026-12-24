# Utilisation

La page d'accueil montre le frigo. Le tracé de la zone et les essais sont dans **Réglages**, puis **Ouvrir les essais** (`/essais`).

## Au quotidien

- **À valider** : chaque passage vu par la caméra, avec sa photo. Vérifier le sens et la quantité, puis **Valider**. **Corriger** change le nom, la marque, la quantité ou le groupe. **Ignorer** l'écarte sans toucher au stock.
- **Mon frigo** : le contenu par groupe, avec marques et quantités. Toucher un produit pour changer sa quantité ou sa fiche. **Ajouter** sert au premier inventaire et aux oublis.
- **Historique** : chaque mouvement fait ici peut être annulé. Un passage annulé revient dans la file. Les changements faits directement dans Grocy n'y figurent pas.
- **Sortis du frigo** (en haut de Mon frigo) : les produits sortis et pas encore revenus. **Remis** les garde en stock, **Retirer** les enlève tout de suite. Sans réponse, ils sont retirés à l'heure indiquée, et l'Historique permet d'annuler. Si on sort un lot et qu'on en remet une partie, tout est considéré comme revenu.
- **Sorties sans marque** : elles apparaissent dans l'Historique (« stock inchangé ») au lieu d'attendre une validation. **Reprendre** les remet dans À valider, par exemple si le sens lu est faux. Un produit sans marque terminé se retire donc à la main.
- **Produits de la porte** : un produit déjà en stock, ignoré deux fois de suite, est rangé tout seul dans l'Historique (« déjà en stock ») au lieu d'être redemandé à chaque ouverture. **Reprendre** le remet dans À valider, et un vrai rachat reste rattrapable depuis l'Historique.
- **Ajout automatique** : un nouveau produit de marque connue est ajouté seul, environ une minute après son passage. L'Historique permet de l'annuler, et **Toujours demander** (Réglages) coupe cette fonction.
- **Réglages** : délai avant retrait (ou « Jamais ») et corrections de marques proposées.
- **Réglages** : mettre la caméra en pause. Rien n'est alors lu ni gardé, même après un redémarrage.

Un produit déjà connu garde son groupe : le changer depuis sa fiche.

## Mode sombre

Dans **Mon frigo**, passe en **Liste** pour filtrer les produits par groupe ou touche un produit sur une étagère pour ajuster sa quantité. Dans **À valider**, utilise **Corriger** pour modifier la fiche avant de confirmer le passage.

| Filtrer le stock | Ajuster la quantité | Corriger une détection |
|:---:|:---:|:---:|
| [![Liste filtrée sur les produits laitiers](screenshots/liste.png)](screenshots/liste.png) | [![Fiche des pommes avec boutons plus et moins](screenshots/quantite.png)](screenshots/quantite.png) | [![Formulaire de correction du lait avant validation](screenshots/correction.png)](screenshots/correction.png) |

Les captures utilisent un stock fictif. [Voir les trois écrans principaux en mode clair](../README.md#aperçu-sur-mobile).

## 1. Cadrer la caméra et tracer la zone

1. Fixer la caméra au-dessus de la porte du frigo, l'objectif vers le bas.
2. Ouvrir la page `/essais`, avec n'importe quel identifiant et le mot de passe `WEB_PASSWORD`.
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

Pour ne plus rien filmer ni envoyer, mettre la caméra en pause dans les réglages, arrêter la pile `fridge-vision` ou débrancher la caméra. Les ouvertures, les notes et la zone restent dans le volume de données.

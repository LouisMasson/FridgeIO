# Vie privée et sécurité

Une caméra dans une cuisine filme aussi les personnes qui y passent. Le projet est conçu pour en garder le moins possible et ne rien exposer.

## Ce qui est filmé et conservé

- La caméra filme en continu, mais seules les **ouvertures** sont enregistrées : 16 images au plus chacune.
- Les images sont **effacées après 14 jours**, ou plus tôt si elles dépassent environ 2 Go. Elles ne sont pas sauvegardées.
- Une image récente (`latest.jpg`) sert au tracé de la zone. Elle est remplacée en continu.
- **En pause**, le flux est fermé en deux secondes environ : aucune image n'est lue ni gardée, et `latest.jpg` est effacée. L'ouverture en cours est jetée. Les ouvertures déjà enregistrées restent.
- L'adresse de la caméra, qui contient son mot de passe, n'est jamais écrite dans les journaux.

## Ce qui est envoyé à Google

- Rien tant que `GEMINI_API_KEY` est vide.
- Avec une clé : les images de chaque ouverture de **moins d'une heure** (16 au plus), dans la limite de 100 analyses par jour. Une personne présente dans la zone peut apparaître sur ces images.
- Avec l'offre gratuite de Google, les conditions d'utilisation des données diffèrent de l'offre payante selon le pays. Les vérifier avant un usage réel.

## Ce qui est exposé

- **Aucun port n'est ouvert sur Internet.** La page et Grocy ne répondent que sur l'adresse du VPN.
- La page exige un mot de passe d'au moins 12 caractères. Sans lui, elle reste fermée.
- La page interdit l'affichage dans un cadre et le code injecté, et ne sert que les images listées pour chaque ouverture.
- Les changements demandés depuis un autre site sont refusés.
- `go2rtc` ne publie aucun port, et son API comme son interface web sont désactivées.
- La route VPN vers la maison ne vise que l'adresse de la caméra.

## Secrets

- Les secrets sont fournis par l'environnement de déploiement, jamais par Git. Seul `.env.example`, sans valeurs réelles, est versionné.
- La clé de Grocy n'est donnée qu'au service `web`. Elle n'est ni journalisée, ni renvoyée au navigateur, pas plus que les messages d'erreur de Grocy.
- La clé d'OpenCode n'est donnée qu'au service `web`. Seuls le nom du produit, la marque lue et le groupe sont envoyés, jamais une image.
- La réponse de Gemini est traitée comme une donnée : elle est validée, et les seules actions qu'elle peut déclencher sont l'ajout d'un produit de marque connue et le retrait d'un produit en stock, tous deux annulables. La consigne demande d'ignorer tout texte visible qui ressemblerait à une instruction.

## Bonnes pratiques pour les photos publiées

Avant de partager une capture : pas de visage, pas de pièce reconnaissable, pas d'écran lisible, et suppression des métadonnées (position GPS notamment).

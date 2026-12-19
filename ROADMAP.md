# Frigo connecté — Roadmap

> Objectif : savoir en temps réel ce qui entre et sort du frigo. Une caméra RTSP au-dessus de la porte capture les mouvements, Gemini reconnaît les produits, l'inventaire est hébergé sur le VPS, et un agent permet de consulter et corriger en conversation (étape 2). **Home Assistant n'est pas utilisé en prod.**

## 1. Architecture cible

> **Décision du 2026-12-16 :** go2rtc et `fridge-vision` tournent sur le **VPS, dans Dokploy**, dès le POC. Le poste de développement ne fait tourner aucun service.
>
> **État au 2026-12-18 :** phases 0 et 1 en place, reconnaissance mesurée sur banc (13 produits sur 13). Prochaine étape : 20 ouvertures devant le vrai frigo. Détail dans [`docs/resultats.md`](docs/resultats.md).

```
MAISON                                      VPS (Dokploy)
Caméra RTSP (Sonoff)                        go2rtc : lit la caméra 1 fois
  │ LAN                                       │ réseau Docker interne
Home Assistant Green                        fridge-vision : mouvement, tampon,
  └─ Tailscale (passerelle vers la     ───►   images nettes, page de réglage
     seule adresse de la caméra)              │
                                            Gemini (cloud), phase 2
                                            Grocy + base, phase 3
                                            Agent inventaire, étape 2
```

Passerelle Tailscale activée le 2026-12-16, limitée à la seule adresse de la caméra. Conséquences : la vidéo sort en continu de la maison (chiffrée par Tailscale), et une coupure Internet arrête la détection.


**Principe clé :** le service ne dépend d'aucun modèle de caméra. Il ne connaît qu'une URL RTSP, ce qui permet de passer plus tard à une caméra plus résolue (Reolink E1 Zoom, Tapo C120…) sans rien changer au code.

| Brique | Où | Rôle |
|---|---|---|
| Caméra RTSP | Au-dessus de la porte | Flux vidéo continu sur le LAN |
| go2rtc | VPS (Dokploy) | Une seule connexion à la caméra, redistribuée au service |
| fridge-vision | VPS (Dokploy) | Détection de l'ouverture, sélection des images, Gemini, page de vérification ; règles et Telegram à venir |
| Gemini Flash-Lite | Cloud Google | Produit, marque, variante, sens, avec deux modèles de secours |
| Grocy + base | VPS (Dokploy) | Source de vérité du stock, interface web |
| Agent inventaire | VPS (étape 2) | Suivi, corrections, chat Telegram |
| Home Assistant | Maison | **Tests seulement**, visionnage du flux |

## 2. Caméra de test : Sonoff CAM-S2

- 1080p (2 MP), objectif 3,8 mm, Wi-Fi 2,4 GHz, USB-C 5 V / 1 A
- RTSP : `rtsp://<user>:<pass>@<IP>:554/av_stream/ch0` (HD) et `/av_stream/ch1` (basse résolution)
- Activation : appli eWeLink → *Device Settings* → *More Settings* → *RTSP* (ou *ONVIF/RTSP*)
- ONVIF disponible à partir du firmware 1.1.5 (utile pour HA)
- **Limite attendue :** 1080p risque d'être juste pour lire les marques. Si la phase 1 échoue sur la lisibilité, on change de caméra, pas d'architecture.

## 3. Stack

| Brique | Choix |
|---|---|
| Relais vidéo | go2rtc (Docker) |
| Service | Python 3.12, FastAPI, OpenCV (`cv2.VideoCapture` sur RTSP), Docker |
| Détection d'ouverture | Différence d'images dans une zone (ROI) dessinée sur la porte |
| Modèle | Gemini 3.5 Flash-Lite par défaut, sortie JSON imposée, derrière `VisionProvider` |
| Stock | Grocy (API REST) via Dokploy |
| Réseau maison ↔ VPS | Tailscale, sans port public |
| Notifications | Bot Telegram |
| Secrets | `.env` (Infisical plus tard si souhaité) |

## 4. Phases

### Phase 0 — Préparation
- [ ] Caméra : RTSP activé, IP fixe réservée dans la box, flux testé dans VLC
- [x] Accès du VPS à la caméra par Tailscale
- [x] VPS : go2rtc et `fridge-vision` déployés dans Dokploy, page accessible par Tailscale uniquement
- [x] Repo `FridgeIO` créé avec ce fichier et `CLAUDE.md`
- [x] Clé API Gemini dans l'environnement de déploiement
- [ ] Token du bot Telegram (phase 4)
- [x] Grocy sur le VPS via Dokploy, accessible uniquement par Tailscale, avec sauvegarde de la base

**Critère de sortie :** le flux de la caméra est lisible depuis le VPS via go2rtc.

### Phase 1 — POC capture
- [ ] Positionner la caméra au-dessus de la porte, angle vers le bas (support imprimé en 3D)
- [x] Le service lit le flux, garde un tampon circulaire d'environ 5 s
- [x] Détection d'ouverture (codée, à régler sur de vraies ouvertures) : mouvement dans la zone de la porte, avec un seuil réglable
- [x] À chaque événement : export des images (pré-roll + pendant), score de netteté, top N dans `data/sessions/<timestamp>/`

**Critère de sortie :**
- les ouvertures sont détectées dans au moins 90 % des cas, avec peu de faux déclenchements ;
- sur 20 sessions, au moins 15 contiennent une marque lisible à l'œil nu.

### Phase 2 — POC identification — GO / NO-GO
- [x] Prompt et schéma JSON (section 6), modèles de secours
- [x] Boutons « Juste / Faux » sur la page pour noter chaque réponse
- [x] Série sur banc : 13 produits sur 13, au moins 10 marques sur 13
- [ ] 20 ouvertures devant le vrai frigo, sens compris
- [x] Script `eval` qui rejoue les sessions et écrit `data/eval/results.csv`

**Critère de sortie :**
- au moins 80 % de produits reconnus ;
- au moins 60 % de marques correctes ;
- au moins 85 % de sens correct.

Sinon, changer de caméra (Reolink E1 Zoom) ou passer au plan B.

### Phase 3 — Inventaire
- [x] Grocy sur le VPS, sur le même réseau Docker que `fridge-vision`
- [x] Page du frigo : validation, contenu par groupe, historique annulable
- [x] Faire correspondre le libellé Gemini à un produit Grocy (comparaison simple, sinon création)
- [x] Entrée → `add`, sortie → `consume`, après validation humaine
- [x] Les passages attendent sur la page si Grocy est injoignable
- [ ] Premier inventaire avec le vrai Grocy
- [ ] Règle « à vérifier » après X jours sans mouvement

### Phase 4 — Boucle Telegram
- [ ] Confiance inférieure au seuil → photo et boutons (Confirmer / Corriger / Ignorer)
- [ ] « Consommé ou jeté ? » pour les produits « à vérifier »
- [ ] Commande `/frigo` qui renvoie le contenu actuel

### Phase 5 — Fiabilisation
- [ ] Catalogue de référence (une photo par produit, envoyée à Gemini comme exemple)
- [ ] Les corrections alimentent le catalogue
- [ ] Ligne virtuelle pour le sens du mouvement
- [ ] Suivi des coûts API

### Étape 2 — Agent inventaire
- [ ] Agent avec accès à l'API Grocy et au journal ; corrections tracées et annulables
- [ ] Chat Telegram : « Qu'est-ce qu'il reste ? », « Qu'est-ce qui périme ? »
- [ ] Hébergement : agent séparé sur le VPS

## 5. Règles métier

| Situation | Action |
|---|---|
| Produit vu entrer | +1 |
| Produit vu sortir | −1 |
| Sortie d'un produit absent du stock | Telegram : erreur ? |
| Non vu depuis X jours | « À vérifier », puis question |
| Confiance inférieure au seuil | Rien n'est écrit, confirmation Telegram |

## 6. Contrat de sortie Gemini (brouillon)

```json
{
  "items": [
    {"product": "yaourt", "brand": "Danone", "variant": "nature", "quantity": 1,
     "direction": "in | out | unknown", "confidence": 0.0, "evidence_frame": 3}
  ],
  "notes": "étiquette partiellement masquée"
}
```

## 7. Risques

| Risque | Parade |
|---|---|
| 1080p insuffisant pour les marques | Rapprocher ou cadrer serré, puis changer de caméra si besoin |
| Flou de mouvement | Bon éclairage, LED d'appoint, geste « montrer l'étiquette » |
| Faux déclenchements (passage devant le frigo) | Zone de détection serrée sur la porte, durée minimale |
| Coupures RTSP | go2rtc + reconnexion automatique |
| Perte de la base Grocy | Sauvegarde dès sa mise en place |

**Plan B** : scan des codes-barres à l'entrée (Grocy + Open Food Facts), et la caméra ne sert qu'aux sorties.

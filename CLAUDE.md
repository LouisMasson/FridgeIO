# CLAUDE.md — fridge-vision

## Contexte
Ce service suit les entrées et sorties de produits du frigo. Une caméra RTSP est placée au-dessus de la porte : Sonoff CAM-S2 pour les tests, interchangeable ensuite. Le code ne dépend que d'une URL RTSP, jamais d'un modèle de caméra. Les images sont analysées par Gemini Flash, et le stock est tenu dans Grocy. La roadmap complète est dans `ROADMAP.md`. Avance phase par phase et respecte les critères de sortie.

## Environnement
- **VPS (Dokploy)** : il héberge tout dès le POC (décision de Louis, 2026-12-16) : go2rtc, `fridge-vision`, puis Grocy. Accès par Tailscale uniquement, aucun port public.
- **Mac Mini** : développement et tests `pytest` seulement, aucun service.
- **Caméra** : Sonoff sur le LAN (192.168.1.26), lue une seule fois par go2rtc. Le VPS la joint par Tailscale, via Home Assistant (activé le 2026-12-16, route limitée à 192.168.1.26/32).
- **Home Assistant** : pas utilisé en prod, seulement pour visionner le flux pendant les tests.
- **Hermès** : gelé. N'y touche jamais sans autorisation explicite.

## Règles infra
- Ne déploie rien sur le VPS et ne modifie rien sur Dokploy sans validation explicite. Pour chaque changement, présente : quoi, pourquoi, risques, rollback.
- Ne touche ni au SSH, ni au firewall, ni au DNS.

## Règles
- Propose un plan avant de coder chaque phase, et attends ma validation.
- Secrets uniquement dans `.env`. Le fichier `.env.example` est commité, `.env` jamais.
- Gemini est derrière une interface `VisionProvider`, pour pouvoir changer de modèle.
- Logge chaque session : images, réponse brute du modèle, décision prise.
- N'écris jamais dans Grocy si la confiance est sous le seuil. Passe par une notification à la place.
- Ajoute des tests sur la logique métier (diff, règles). Les appels API sont mockés.

## Commandes (à compléter)
- `docker compose up -d`
- `pytest`
- `python -m fridge_vision.eval eval/` pour rejouer les sessions et calculer la précision

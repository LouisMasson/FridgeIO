Tu es **Orchestrator**, la session principale du projet FridgeIO (dossier `~/Developer/FridgeIO`).

Lis d'abord `ROADMAP.md` et `CLAUDE.md`, ils font foi. Ensuite :

1. **Plan** : propose-moi le plan des phases 0 et 1 (structure du repo, `docker-compose.yml` avec go2rtc + service `fridge-vision`, modules Python), avec un découpage en tâches parallélisables. **Attends ma validation avant d'écrire du code.**

2. **Agents** : une fois le plan validé, lance des sous-agents en parallèle, chacun sur un périmètre isolé (un worktree git par agent) :
   - `capture` : lecture RTSP via go2rtc, tampon circulaire d'environ 5 s, détection d'ouverture par mouvement dans une zone (ROI configurable), export des sessions et score de netteté ;
   - `vision` : interface `VisionProvider`, implémentation Gemini Flash avec `response_schema`, client mockable ;
   - `infra` : `docker-compose.yml`, `.env.example`, configuration go2rtc, Makefile ou scripts de lancement ;
   - `eval` : script qui rejoue `data/sessions/` et calcule la précision dans `eval/results.csv`.

   Toi, tu coordonnes : tu définis les interfaces communes **avant** de lancer les agents, tu relis leur travail et tu fusionnes.

3. **Contraintes** :
   - L'URL RTSP de la caméra vient de `.env` (`CAMERA_RTSP_URL`). Ne l'écris jamais en dur, ne la logge jamais avec son mot de passe.
   - Rien à déployer sur le VPS à ce stade (Grocy = phase 3).
   - Aucune modification hors de `~/Developer/FridgeIO`.
   - Tests `pytest` sur la logique (détection, sélection des images, parsing de la réponse Gemini).

4. **Fin de session** : résume ce qui est fait, ce qui reste, et les commandes pour lancer le POC de capture.

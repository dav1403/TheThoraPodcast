# Plan — réencodage de l'audio en 64 kbps mono

Statut : **plan, non lancé** (décembre 2026).

## Pourquoi

Facture Cloudflare R2, période du 20/11 au 20/12/2026 (mesures GraphQL Analytics du 06/12) :

| Poste | Volume | Coût |
|---|---|---|
| Stockage | 1 346 Go, ≈ 100 000 objets, +≈ 1 Go/jour | ≈ 20 $/mois, et ça augmente |
| Opérations classe A / B | 45 k / 1,07 M | 0 $ (sous le niveau gratuit) |
| Bande passante sortante | — | 0 $ (gratuite sur R2) |

Presque tout le stockage, ce sont les MP3 des cours (≈ 42 000 fichiers). Ils sont encodés en
**128 kbps stéréo** (`build_ffmpeg_encode_cmd`, `preferredquality: "128"` dans
`process_podcasts.py`), un débit pensé pour la musique. Pour de la parole, **64 kbps mono**
reste très confortable. On divise par 2 la taille des fichiers :
≈ 670 Go économisés, **≈ 10 $/mois tout de suite**, et la croissance mensuelle est elle aussi
divisée par 2.

## Principes

1. **Même clé R2, donc même URL.** Le fichier est remplacé sur place. Les flux RSS, les
   `<guid>`, les pages et les liens Apple/Spotify/Deezer ne changent pas. Aucune plateforme ne
   voit un « nouvel » épisode. C'est déjà ce que fait `scripts/reprocess_trim.py`.
2. **On ne remplace jamais un fichier sans contrôle.** Le fichier réencodé doit être décodable,
   d'une durée égale à ±1 s près, et plus petit. Sinon l'original est gardé.
3. **Les originaux restent récupérables depuis YouTube**, comme pour `repair_missing_audio.py`.
   Pas de sauvegarde complète, qui doublerait le stockage pendant l'opération. Seulement un
   filet de sécurité par lot (étape 4).
4. **Tout passe par le bail d'état (lease) du pipeline.** `file_size` (la taille déclarée dans
   le flux RSS) est mis à jour dans `entries.json` uniquement sous ce bail, comme pour toute
   autre écriture d'état.

## Étapes

### Étape 0 — Écoute comparative (30 min, décision)
- Choisir 5 cours représentatifs : français, hébreu, salle avec écho, voix faible, Zoom.
- Les encoder en 64k mono et en 48k mono :
  `ffmpeg -i in.mp3 -ac 1 -ar 44100 -b:a 64k -map_metadata 0 out.mp3`.
- Les écouter au casque et sur haut-parleur de téléphone. **Décider du débit.** 64k est la
  recommandation ; 48k gagnerait encore 25 % mais s'entend parfois sur les voix aiguës.

### Étape 1 — Arrêter la croissance à 128k (petit changement, immédiat)
- `process_podcasts.py` : `build_ffmpeg_encode_cmd`, et l'option `preferredquality` de yt-dlp
  → `-ac 1 -b:a 64k`.
- Mettre à jour les tests existants (`tests/test_intro_trim.py`) qui figent la commande ffmpeg.
- Effet : chaque nouveau cours pèse 2 fois moins dès le lendemain, sans toucher à l'existant.

### Étape 2 — Script `scripts/reencode_audio.py` (sur le modèle de `reprocess_trim.py`)
Pour chaque entrée d'une chaîne :
1. Clé R2 déduite de `audio_url` (`r2_key_from_url` existe déjà).
2. Sauter si le fichier est déjà en mono ≤ 64k (`ffprobe`). Le script peut donc être relancé
   sans risque, et reprendre là où il s'était arrêté.
3. Télécharger le fichier (lecture R2 gratuite), réencoder, contrôler (principe 2).
4. Remettre le fichier sous la même clé, avec le même `Content-Type` et `Cache-Control`.
5. Écrire la nouvelle taille dans `entries.json` (`file_size`, utilisé pour la balise
   `<enclosure length>`).
6. Journal par fichier : `_reencode/log/<date>.jsonl` dans R2 (clé, ancienne taille, nouvelle
   taille, durées, statut).

Options : `--channel`, `--limit N`, `--dry-run` (contrôles faits, aucun envoi), `--bitrate`.
Tests unitaires : choix « à faire / déjà fait », contrôle de durée et de taille, mise à jour de
`file_size`.

### Étape 3 — Workflow `reencode_audio.yml` (déclenchement manuel, par lots)
- `workflow_dispatch` avec les paramètres `channel` et `limit` (par défaut 1 500 fichiers par
  run).
- Prend le bail d'état, restaure l'état, lance le script, pousse l'état, rend le bail. Même
  enchaînement que le pipeline, avec le même groupe de concurrence : jamais en même temps que
  l'ingestion.
- Débit attendu : environ 400 à 600 fichiers par heure sur un runner (l'encodage d'un MP3 en
  mono va environ 100 fois plus vite que la durée réelle, et le transfert depuis R2 est
  rapide). Il faut donc **3 à 4 h par lot de 1 500**, et ≈ 30 lots pour tout le catalogue.
- Rythme proposé : 1 lot par nuit hors des heures du pipeline, ou 2 à 3 par jour. On finit en
  **2 à 4 semaines**. Pas d'urgence : l'économie arrive progressivement.

### Étape 4 — Lot pilote, puis montée en charge
1. `--dry-run` sur une petite chaîne (`rav-liran-ishai`, 29 cours) → vérifier les tailles
   prévues.
2. Vrai lot sur cette chaîne. Garder les originaux 7 jours sous `_reencode/backup/` (pour
   29 fichiers, c'est négligeable). Écouter 3 cours sur le site, sur Apple et sur Spotify.
3. Une grosse chaîne en français, puis une en hébreu, chacune sans sauvegarde. Vérifier la
   nouvelle taille du stockage dans le tableau de bord R2.
4. Puis le reste, chaîne par chaîne, la plus volumineuse d'abord (`rav-avraham-ifrah` ≈ 9 000
   cours, `Rav-Chemouny-Benyamin` ≈ 5 600, `rav-benayahu-shmueli` ≈ 4 500…).

### Étape 5 — Fin
- Supprimer `_reencode/backup/`.
- Comparer la facture du mois suivant.
- Documenter le nouveau débit dans `CLAUDE.md`.

## Coûts de l'opération

| | Volume | Coût |
|---|---|---|
| Lectures R2 (GET) | ≈ 42 000 | 0 $ (≈ 0,4 % du niveau gratuit mensuel) |
| Écritures R2 (PUT + multipart) | ≈ 100 000 à 150 000 | 0 $ (sous le million gratuit) |
| GitHub Actions | ≈ 100 h de runner | gratuit si le dépôt est public, sinon à vérifier selon le quota du compte |
| Stockage pendant l'opération | baisse progressive | — |

## Risques et parades

| Risque | Parade |
|---|---|
| Qualité jugée insuffisante | Étape 0. Débit en paramètre, réversible depuis YouTube pour un cours donné. |
| Collision avec le pipeline sur `entries.json` | Bail d'état + même groupe de concurrence (étape 3). |
| Plateformes qui gardent l'ancienne taille en cache | Sans conséquence : l'URL ne change pas. Apple et Spotify relisent le fichier au besoin. |
| Fichier corrompu après envoi | Contrôle avant remplacement. Journal JSONL pour retrouver et réparer (`repair_missing_audio.py`). |
| Lot interrompu (timeout du runner) | Le script peut reprendre : les fichiers déjà faits sont sautés. |

# Import, planification et surveillance

Référence technique. Chaque partie se met en service et se retire séparément.

## 1. Vidéos qui ne sont pas encore importables

Règles : `scripts/video_availability.py`. Suivi : `backfill_state.json[chaîne].deferred`.

| Situation sur YouTube | Statut | Prochaine vérification |
|---|---|---|
| Première ou direct annoncé | `upcoming` | à l'heure annoncée + 15 min, au plus tard 24 h ; en retard : après un délai égal au retard (30 min à 24 h) ; 7 j au-delà d'un mois |
| Direct en cours | `live` | 1, 2, 4 puis 6 h |
| Direct terminé, enregistrement pas prêt | `processing` | 1, 2, 4, 8 puis 12 h ; tentée quand même après 48 h ; une fois par semaine après 12 essais, sans fin |
| Titre ou date manquants | `incomplete` | 1, 2, 4… 24 h |
| Privée, supprimée, absente de l'API | `absent` | chaque jour ; abandonnée après 3 vérifications sur au moins 72 h |

Une vidéo reportée ne prend aucune place du budget, n'entraîne aucune pause et
n'est pas marquée comme traitée (au-delà de 5 refus « pas prêt » dans une
exécution, chaque refus reprend une place et une pause, pour ménager YouTube). L'étape des nouveautés la voit aussi : elle
peut l'importer avant la date prévue.

## 2. Relevé de santé

`scripts/pipeline_health.py`, écrit en fin d'exécution dans `_state-health.json`
(R2, hors de l'état : ni génération, ni déploiement). Lecture :
`py scripts/pipeline_health.py show --file <copie locale>`.

- `scope` : `working`, `working_nothing_new`, `partial_failure`,
  `publication_interrupted`, `general_incident`. L'arrêt complet ne peut pas s'y
  lire (rien ne s'écrit) : il se lit dans les exécutions GitHub.
- `last` : dernières dates (lancement, fin, succès, lecture YouTube, cours
  détecté, importé, audio, titres, flux, état publié).
- `channels` : statut, dernier cours à la source et sur TTP, retard, cours
  manquants, échecs, cause, historique restant.
- `freshness` : délai entre publication et import des cours récents, sur 30 jours.

Une chaîne silencieuse est `quiet`, jamais en panne.

## 3. Surveillance

`cloudflare/scheduler/src/monitor.js` (règles) et `monitor_io.js` (lecture,
mémoire). Sortie unique : le journal du Worker. Variables : `MONITOR_MODE`
(`off` ou `simulate`), `NO_SUCCESS_HOURS`, `HEALTH_URL`, liaison KV
`MONITOR_STATE`.

| Niveau | Exemples | Confirmation |
|---|---|---|
| 1 incident technique | aucun succès depuis N h, échecs répétés, exécution bloquée, YouTube refusé, site non déployé | 2 observations (arrêt : immédiat, le délai est dans le seuil) |
| 2 divergence | cours importable absent depuis 12 h, source illisible 3 fois | 2 observations, niveau 1 après 48 h |
| 3 dégradation | fraîcheur sous l'objectif, relevé périmé, surveillance aveugle | 4 observations (2 h) |

`NO_SUCCESS_HOURS` : 12 avec les seuls déclencheurs GitHub, 4 avec le planificateur.

## 4. Planificateur

`cloudflare/scheduler/src/schedule.js`. Le Worker se réveille toutes les 30 min
et lance une exécution seulement si aucune n'a réussi, ni n'est en cours, dans
l'intervalle voulu. `RUNS_PER_DAY` : 6, 12, 16, 24 ou 48. `SCHEDULER_MODE` :
`simulate` (écrit ses décisions) ou `dispatch` (lance réellement). Les
déclencheurs GitHub restent en place, en secours. Un échec isolé est relancé dans
l'heure ; plusieurs de suite gardent le rythme normal. Une exécution ouverte depuis
plus de 7 h ne bloque plus. Une liste GitHub vieille de 3 jours est ignorée : le
Worker revient à des heures fixes.

## 5. Suspendre l'import d'une chaîne

Dans `channels.json` : `"ingest": false` (booléen, sans guillemets).

| Réglage | Nouveaux cours | Historique | Flux RSS | Site et application | Audio |
|---|---|---|---|---|---|
| `"ingest": false` | arrêtés | arrêté | conservé | conservés | conservé |
| `"syndication": false` | continuent | continue | marqué « ne pas référencer » | conservés | conservé |
| `"enabled": false` | arrêtés | arrêté | plus mis à jour | chaîne retirée | conservé |

Continuent pour une chaîne suspendue : écriture de son flux, pages, thèmes et
transcriptions des cours déjà présents.

Reprise : retirer le champ. Les cours publiés entre-temps sont importés. Pour ne
pas les reprendre, ajouter d'abord leurs identifiants à `processed.json`.

L'import manuel d'une chaîne (`bootstrap_channel.py`) n'est pas bloqué : c'est un
geste explicite.

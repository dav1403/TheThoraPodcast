# The Torah Podcast : préproduction portable, hors ligne

**Le vrai code candidat, sur un catalogue entièrement fictif.** Aucun cours, rav, son ou image réels. Aucun secret, aucun service de production, aucun réseau. Ne pas publier.

## Lancer
Python suffit, sans rien installer (essayé avec 3.11 et 3.14) :

`python serveur.py serve site`

Puis ouvrir http://localhost:8321/. Un bandeau rouge rappelle la version. Ctrl+C arrête.

⚠️ Ne pas utiliser `python -m http.server` : il ne sait pas avancer dans un son, et toute reprise semblerait en panne.

## Vérifier automatiquement
`pip install playwright` puis `playwright install chromium`, et :

`python verifier.py`

Options : `--moteur webkit`, `--moteur firefox`, `--appareil "iPhone 13"`, `--navigateur /chemin/vers/chrome`.

## Contenu
| Élément | Rôle |
|---|---|
| `MANIFESTE.json` | Commit, puis empreinte SHA-256 et empreinte git de chaque fichier de code |
| `site/js/utils.js` | Lecteur, reprise, historique, favoris, recherche : octet pour octet celui du commit |
| `site/*.html` | Pages du site (accueil, Rabbins, Derniers cours, Favoris, Réglages, Thèmes, Paracha, Bein Hametsarim, Daf Hayomi, lecteur intégrable), octet pour octet, puis pages de rav et de cours fabriquées par le vrai générateur |
| `generateur/` | Le générateur, pour lecture |
| `site/feeds/`, `channels.json` | Catalogue fictif : 5 chaînes, 3 en français et 2 en hébreu, et un intervenant |
| `site/son/` | Deux vrais fichiers MP3 (3 et 6 min) ; les autres sons sont fabriqués par le serveur, à la bonne durée |

Le son est un bip par seconde, plus aigu toutes les dix secondes : on entend la vitesse et les sauts.

## Parcours à essayer
1. Lancer « Emouna et confiance » (MP3 de 6 min), avancer à 3 min, changer de page, reprendre par la barre.
2. Passer à 1,5×, lancer un autre cours.
3. Ajouter un cours et un rav aux favoris, ouvrir Mes favoris, revenir à l'accueil.
4. Chercher « émouna », « l’amour », « roch-hachana », « אֱמוּנָה ».
5. Régler la langue des cours sur l'hébreu.
6. Laisser un cours se terminer : le suivant s'enchaîne.

Repartir de zéro : vider les données du site dans le navigateur.

## Ce que le serveur change à l'affichage
Les fichiers sur le disque ne changent pas. Au moment de les envoyer, le serveur ajoute le bandeau et `noindex`, retire le script Google et les `preconnect`, dirige les sons vers le PC, interdit tout autre site (règle CSP) et neutralise les clics vers l'extérieur. Un lien neutralisé est noté dans la console.

## Limites connues du code, à ne pas prendre pour des pannes du paquet
- « bita-hon » et « bitahon » donnent des résultats différents : le trait d'union vaut une espace.
- Un texte tapé dans la recherche de l'accueil avant la fin du chargement attend la touche suivante.

## Ce que ce paquet ne montre pas
Vrais sons, recherche dans les transcriptions, Espace rav, anciennes pages, pages Hiloula, Hitat et Hayom Yom, volume réel (42 187 cours, donc aucune mesure de vitesse), horaires de Chabbat et page du jour du Daf (services extérieurs), Safari et téléphones réels. Quelques noms de ravs restent dans le code public du site.

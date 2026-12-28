# Tests automatiques Tomadi

Lancer : double-clic sur `RUN_TESTS.bat` (suite rapide), ou `RUN_TESTS.bat --all` (avec Excel réel, parité Fiji et exports complets).
En ligne de commande : `.venv\Scripts\python.exe -m pytest` (tout) ou `-m "not slow"` (rapide).

Fiji est trouvé automatiquement via la variable `TOMADI_FIJI` ou le dossier enregistré par l'interface (`~/.sg_tomhadi_v4.json`). Sans Fiji ou sans Excel, les tests concernés sont **ignorés (skipped)**, pas réussis.

| Fichier | Ce qui est vérifié | Référence indépendante |
|---|---|---|
| `test_synthetic_generator.py` | La vérité terrain synthétique elle-même | Géométrie des disques |
| `test_measure_synthetic.py` | Comptage, attribution aux cellules, aires, statuts, filtres, corrections manuelles, Conservative / Watershed / Progressive | Images synthétiques à vérité connue (`synthetic.py`) |
| `test_invariants_example.py` | Invariants du dossier §9.3 sur les 4 images réelles, pour Local, Legacy **et Fiji natif** | Cohérence interne (somme, partition, bilan d'audit) |
| `test_io.py` | Appariement des fichiers, priorités, ambiguïtés, parseur puits/photo, validation des TIFF et des masques | Arborescences et fichiers générés |
| `test_metrics.py` | Les 29 indicateurs, cas limites | Calcul numpy indépendant + valeurs à la main |
| `test_stats.py` | Holm (famille fixe), tests appariés / indépendants, complete-case, agrégation puits → expérience, garde-fous ; P0.8 : tests non définis sans p ni étoiles, omnibus, effet + IC 95 %, plus petit p atteignable, conclusions, avertissement avant analyse, rapport complet (lignes + figures) | `scipy.stats` appelé directement, implémentation Holm indépendante, **R** (`t.test`, `wilcox.test` exact ; test sauté si R absent, variable `RSCRIPT` sinon) |
| `test_corrections.py` | Corrections manuelles : restent actives si seuls aire / séparation / dossier Fiji changent ; inactives avec raison si détection, image ou masque changent ; réapplication des points valables ; fichiers V7 (sauvegarde, conversion, conservation) ; batch réel | Images synthétiques, `compute` avec corrections passées directement (mécanisme V7) |
| `test_gui_corrections.py` | La vraie fenêtre Tk pilotée (dialogues simulés) : ouverture avec fichier V7, statut, « Reapply valid points », sauvegarde, batch | Fichiers et manifeste produits |
| `test_cli.py` | Presets (aller-retour, tout ce qui est douteux refusé), options qui remplacent le preset, arrêts là où l'interface pose une question, corrections appliquées par la CLI ; **CLI avec le preset sauvé par la vraie fenêtre = batch de l'interface** (chaque cellule, chaque fichier texte, manifeste) ; moteur Fiji par la CLI = batch direct ; ancienne commande V7 = résultat V7 | Run de l'interface pilotée, appel direct de `sg_v4.batch` |
| `test_area_methods.py` | **Expérimental** (`sg_area_methods.py`, pas dans l'application) : les méthodes actuelles reproduites à l'identique ; Progressive hiérarchique résout un amas que Progressive abandonne ; aire Half-max indépendante de la luminosité | Application elle-même, images synthétiques |
| `test_halfmax_app.py` | **V8, option expérimentale** Half-max : désactivée par défaut, hors signature des corrections, presets V7 (`/1`) lus sans Half-max, option CLI ; activée, elle n'ajoute que son classeur et ses images de contrôle (tout le reste identique) | Run EXAMPLE sans l'option |
| `test_v10_datasets.py` | **V10** : reconnaissance des conditions (exact, faute de frappe, Glu/Asp ambigus, conflit, inconnu ; dossier jamais coupé en mots ; conditions.csv prioritaire ; EXAMPLE inchangé), refus CLI et `--only`, plusieurs dossiers, choix des fichiers (mêmes chiffres, manifeste exact), préférences d'affichage | — |
| `test_v10_quick_wins.py` | **V10** : noms de fichiers (date ISO, technique, heure, code unique ; jamais deux fois le même), technique « Other… » validée et gardée (vraie fenêtre), bulle d'aide sur chaque contrôle, réticule qui ne couvre pas le pixel détecté, curseur utilisable par Tk | — |
| `test_calibration.py` | **V10** : assistant de calibration — points testés = points de l'analyse, appariement un à un, réglage connu retrouvé, biais contrôle/traité signalé, groupe trop pauvre signalé, zones équilibrées et réparties sur toutes les images, candidats indépendants des réglages testés, rapport relu, fenêtre pilotée de bout en bout | — |
| `test_qt.py` | **V10** : nouvelle interface PySide6 (sans écran) — réglages et aperçu = moteur, correction manuelle + Run = cellules d'un appel direct à `sg_v4.batch`, condition inconnue qui bloque le Run et se débloque en la tapant. Display, audit (liste Fiji identique / point manquant), fusion = appel direct cellule par cellule, assistant de calibration de bout en bout. Sauté si PySide6 n'est pas installé | — |
| `test_cellpose.py` | **V10** : module Cellpose — images sans masque trouvées, masque écrit apparié par le scan et donnant la même analyse que le masque d'origine, même préparation d'image que Cellpose_Auto_V4, jamais de remplacement, erreurs signalées, pile Z refusée, réglages validés, interface classique de bout en bout ; vrai Cellpose sur une image (sauté s'il n'est pas installé) | — |
| `test_prism_v9.py` | **V9** fichier Prism : étoiles dans les noms de colonnes = tests au niveau expérience, aucune étoile si non testable ou non testé, résumé (n, moyenne, SD, SEM, médiane, quartiles, puits, expériences, différence, p ajusté), panneaux identiques aux figures avec Control, ordre des tableaux | `numpy`, lignes de tests de `sg_report` |
| `test_regression_baseline.py` | Résultats et exports **identiques à la V7** (`baseline/`, tag `v7-reference`) | Baseline V7 |
| `test_excel_formulas.py` | Les 29 formules recalculées par le **vrai Excel** du PC | Valeurs Python |
| `test_excel_limits.py` | Aucune table tronquée en silence au-delà de 1 048 576 lignes : feuille Granules paginée, erreur explicite ailleurs (limite abaissée par monkeypatch) | Lecture directe du XML des classeurs |
| `test_safeload.py` | Chargement des `_seg.npy` sans exécuter de code : masques EXAMPLE identiques à `np.load`, fichier piégé refusé et jamais exécuté | `np.load` + pickle malveillant |
| `test_run_integrity.py` | Échec simulé à chaque étape d'export : jamais de dossier final sans `manifest.json` complet ; hash des entrées ; image en échec tracée ; fichier modifié, supprimé ou ajouté détecté | Hash recalculés indépendamment |
| `test_fiji_native.py` | Pont natif, et parité avec la commande Fiji *Find Maxima… → List* (48 combinaisons) | Fiji lui-même |

Tests marqués `known_bug` (affichés `XFAIL`) : ils décrivent un défaut confirmé de l'audit encore ouvert (aucun aujourd'hui). Un passage inattendu fait échouer la suite (`strict`), ce qui oblige à mettre à jour le test en même temps que la correction. E1 à E7, R3 et R4 sont corrigés (P0.2 à P0.8) et leurs tests sont devenus des tests normaux.

Différences d'export volontaires par rapport à la V7 : chacune est listée dans `ALLOWED_EXPORT_CHANGES` (`test_regression_baseline.py`) avec l'étape et la raison. Toute autre différence fait échouer le test, et une entrée qui ne correspond plus à rien aussi. Historique : `docs/CHANGELOG.md`.

Règle : un changement scientifique volontaire s'accompagne d'une **nouvelle baseline validée**. On ne modifie jamais un test de régression pour le faire passer.

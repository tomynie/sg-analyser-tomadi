# Ligne de commande (`sg_cli.py`)

Même code et mêmes vérifications que le bouton *Run batch analysis* de l'interface. Avec le preset enregistré
par l'interface, le résultat est **identique** : chaque cellule de chaque classeur, chaque fichier texte et le
manifeste (vérifié par `tests/test_cli.py`).

## 1. Enregistrer le protocole depuis l'interface

*File > Save settings as preset…* écrit un fichier JSON (`TomadiPreset/2` en V8) avec :
- tous les réglages de détection ;
- l'induction du stress, le mode QC et la case « expériences indépendantes » ;
- les choix statistiques (design, test, comparaisons, niveau des points).

Le dossier Fiji n'y est pas, car il dépend de l'ordinateur. L'identité de l'expérience (ID, nom, passage, date)
n'y est pas non plus : elle reste dans `tomadi_experiment.json`, à côté des données.

Un preset `TomadiPreset/1` (V7, avant l'option Half-max) est toujours accepté : il est lu avec
`half_max = false`, ce qu'il faisait réellement. Un preset `/1` qui contiendrait `half_max` est refusé.

## 2. Lancer une analyse

```powershell
.venv\Scripts\python.exe sg_cli.py run --input "D:\Data\HS_rep1" --output "D:\Results" --trusted-cellpose --preset protocole_HS.json
```

- Le run est écrit dans `D:\Results\SG_V8_<identifiant>` : dossier `_INCOMPLETE` tant que ce n'est pas fini, puis `manifest.json`.
- Sont lus comme dans l'interface : `conditions.csv`, `tomadi_experiment.json` et les corrections manuelles (`tomhadi_manual_edits.json`, mêmes règles de validité).
- `--dry-run` fait les vérifications et affiche le récapitulatif sans rien analyser.
- Une option donnée explicitement remplace la valeur du preset. Par exemple : `--threshold 50`, `--split`, `--qc-mode "All views"`, `--independent`, `--design Independent`, `--experiment-id EXP-12`, ou `--set min_circularity=0.6` pour n'importe quel autre réglage.
- **Pas de moteur implicite** : sans `--preset`, `--engine` est obligatoire, sinon refus (code 2). Avec `--engine` seul, la prominence suit la règle de l'interface : 3 pour Local multiscale, 30 pour Fiji natif et Legacy Python.
- `--half-max` (expérimental, désactivé par défaut) ajoute `Half_max_EXPERIMENTAL.xlsx` ; aucun autre résultat ne change. Définition : `HALF_MAX_DEFINITION.md`.
- Moteur Fiji : dossier pris dans `--fiji-dir`, sinon dans la variable `TOMADI_FIJI`, sinon celui enregistré par l'interface.

## 3. Quand l'interface poserait une question, la ligne de commande s'arrête

| Situation | Interface | Ligne de commande |
|---|---|---|
| Corrections manuelles qui ne seront pas appliquées | Liste + « Continuer sans elles ? » | Arrêt (code 2) avec la liste, sauf `--allow-inactive-corrections` |
| Heat Shock et arsénite mélangés dans les noms | Refus | Refus (code 2) |
| Induction choisie ≠ noms de fichiers | « Continuer ? » | Arrêt (code 2), sauf `--allow-method-mismatch` |
| Condition inconnue, ambiguë (Glu, Asp) ou dossier ≠ fichier (V10) | Bouton *Conditions* orange, Run bloqué jusqu'au choix | Arrêt (code 2), sauf `conditions.csv` ou `--allow-unrecognised-conditions` |
| Fichiers Cellpose de confiance | « Confirmez » | `--trusted-cellpose` obligatoire |
| Design qui ne peut pas atteindre p < 0,05 | Avertissement | Même avertissement dans le récapitulatif |

Codes de sortie :
- 0 : terminé ;
- 1 : terminé, mais des images ont échoué (voir *Image QC* et `manifest.json`) ;
- 2 : refusé avant de commencer ;
- 3 : le run a échoué (le dossier garde le suffixe `_INCOMPLETE`).

## 4. Autres commandes

- `sg_cli.py preset protocole.json --engine "Fiji native" --prominence 30 …` : écrit un preset à partir d'options.
- `sg_cli.py verify D:\Results\SG_V8_…` : vérifie qu'un run est complet et non modifié (hash du manifeste).

## 5. Ancienne commande V7

`sg_v4.py --input … --output … --trusted-cellpose --engine … [--prominence --threshold --split --split-method --method]`
fonctionne toujours, avec la même disposition qu'en V7 : le run est écrit dans `--output` lui-même. Deux différences
volontaires :
- `--engine` est maintenant **obligatoire**. Pour retrouver exactement la commande V7, ajouter
  `--engine "Local multiscale"` : la prominence est alors de 3, comme en V7.
- Les corrections manuelles du dossier sont appliquées selon les mêmes règles que l'interface. La V7 les ignorait
  sans rien dire.

Pour un preset, utiliser `sg_cli.py run --preset …`.

## Options V10

- `--only SOUS-DOSSIER` (répétable) : ne lire que ces sous-dossiers de `--input`, comme *Several folders…*.
- `--outputs LISTE` : `all` (défaut) ou liste séparée par des virgules parmi `condition_workbooks, global_workbook, prism_pzfx, prism_excel, graphs_png, graphs_pdf, graphs_svg, control_images`. Technical_data et manifest.json sont toujours écrits.
- `--method` accepte aussi un nom de technique libre (1 à 40 caractères).

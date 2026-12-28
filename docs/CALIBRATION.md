# Assistant de calibration (V10)

*Analysis > Calibration assistant…* : choisir la **prominence** et l'**intensité brute minimale** (`count_min`) à partir
de granules marqués à la main, pour **une expérience**, avec **les mêmes réglages pour toutes les conditions**.
Le seuil d'aire (45) et les autres réglages ne sont pas touchés. Rien n'est appliqué sans clic sur *Apply proposal*.

Code : `sg_calibration.py` (calculs, sans interface) et `sg_calibration_ui.py` (fenêtre). Tests : `tests/test_calibration.py`.

## Pourquoi ces choix

| Risque | Parade |
|---|---|
| Marquer différemment contrôle et traité (biais de l'observateur) | Zones tirées au hasard, autant de zones de contrôle que de traitées, montrées **mélangées, sans le nom de la condition** |
| Une vérité qui dépend des réglages testés | Dans chaque zone, **tous** les maxima trouvés au réglage le plus permissif (prominence 5, sans filtre d'intensité ni de contraste) sont montrés de la même façon (anneau gris). On clique ceux qui sont de vrais granules et on **ajoute** ceux qui manquent |
| Tester autre chose que l'analyse réelle | Chaque couple (prominence, intensité) passe par **la vraie détection** (même moteur, même code, image entière, Fiji natif compris). Les points comptés sont exactement ceux de l'analyse (test `test_counted_points_are_the_analysis_points`) |
| Un réglage trop ajusté aux zones marquées | Précision honnête par **validation croisée « une image laissée de côté »** : le réglage est choisi sans une image puis noté sur elle |
| Un réglage qui détecte mieux une condition que l'autre | Rappel, précision et rapport *détectés / marqués* **par groupe** ; avertissement si l'écart dépasse 0,10 (à partir de 20 granules marqués par groupe, sinon cela est écrit) |
| Un optimum fragile | Tous les réglages à moins de 0,02 F1 du meilleur sont listés (plateau) ; avertissement si le meilleur est au bord de la grille ou si la validation croisée fait varier la prominence de plus d'un facteur 2 |
| Trop peu de données | Avertissement en dessous de 150 granules marqués, ou si F1 < 0,8 |

## Calcul

- Zones de 64 × 64 px, au moins 60 % dans les cellules (sinon la meilleure couverture possible de l'image, au moins 50 %).
  Les zones sont réparties à tour de rôle entre les images de chaque groupe, pour ne pas oublier les images aux cellules
  petites ou éparses. La graine du tirage est enregistrée.
- Un point détecté à **2 px ou moins** d'un granule marqué compte comme le même granule. L'appariement est un à un
  (algorithme hongrois) : deux détections sur un granule = 1 juste + 1 fausse.
- Score = F1 de toutes les zones ensemble (précision × rappel). En cas d'égalité, on garde le réglage le plus proche du réglage
  actuel.
- Grille :
  - Fiji natif et Legacy : prominence 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 80, 100 ;
  - *Local multiscale* (autre échelle) : 1, 2, 3, 4, 5, 6, 8, 10, 12, 15 ;
  - intensité minimale : 0, 10, 20, 30, 40, 50, 60, 80, 100 ;
  - le réglage actuel est toujours ajouté, pour pouvoir le comparer.

## Utilisation

1. Ouvrir le jeu de données : contrôle et traité de la **même** expérience, conditions reconnues.
2. Choisir le moteur et les autres réglages, puis *Analysis > Calibration assistant…*. Garder 16 zones, sauf si les granules
   sont rares.
3. Dans chaque zone :
   - clic gauche sur un anneau gris : c'est un granule (vert) ;
   - clic gauche ailleurs : granule oublié par la détection (cyan) ;
   - clic droit : retirer une marque ;
   - ne juger que le carré clair ; le bord sombre sert de contexte ;
   - une zone sans granule est valable.

   Les marques sont enregistrées à chaque zone. *Save and close* permet de reprendre plus tard.
4. *Finish and compute* (environ 15 s pour 4 images avec Fiji) affiche :
   - la proposition et le réglage actuel ;
   - l'estimation honnête ;
   - le tableau contrôle / traité ;
   - les avertissements.
5. *Apply proposal* met les deux valeurs dans l'interface. Une confirmation est demandée s'il y a des avertissements.

## Traçabilité

`tomadi_calibration.json` (schéma `TomadiCalibration/1`), à côté des images, contient :

- la date, la graine, le moteur, le canal, la tolérance et la grille ;
- chaque zone avec sa condition, ses candidats et ses marques ;
- la proposition, le réglage actuel, la validation croisée, le plateau, les scores par groupe, les avertissements ;
- le F1 de chaque couple de la grille.

À citer dans les méthodes : « prominence et intensité minimale choisies par l'assistant de calibration Tomadi V10
(N granules marqués à l'aveugle dans M zones, F1 en validation croisée = …) ».

## Limites

- La vérité est le jugement d'une personne. Idéalement, deux personnes marquent les mêmes zones (graine identique) ; leur
  accord donne le plafond atteignable.
- Un granule absent des anneaux gris peut être ajouté, mais aucun réglage de la grille ne pourra le trouver : il fait baisser
  le rappel de tous les réglages de la même façon.
- Le réglage vaut pour le moteur, le canal et les autres réglages utilisés pendant la calibration. Les changer demande de
  recalculer (les marques restent valables, *Continue earlier marks*).

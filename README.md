# watt-data

Robot de données de l'app **Watt** (bornes de recharge, Gis Innov Limited).

Toutes les 15 minutes, GitHub Actions télécharge la base nationale officielle des points de recharge (IRVE,
[transport.data.gouv.fr](https://transport.data.gouv.fr), Licence Ouverte 2.0), la compacte avec
`scripts/build.py` et publie sur GitHub Pages :

| Fichier | Contenu | Taille |
|---|---|---|
| `stations.json.gz` | stations regroupées (position, nom, adresse, opérateur, prises, puissance, paiement, horaires) | ≈ 2 Mo |
| `live.json.gz` | par station : points libres / occupés / hors service / inconnus + horodatage | ≈ 0,3 Mo |
| `meta.json` | date de génération, comptes, tailles | — |

La base statique (≈ 130 Mo) n'est téléchargée qu'une fois par jour (cache). Un commit quotidien de `data/meta.json`
garde le robot actif (GitHub désactive les tâches planifiées après 60 jours sans activité).

Format de `stations.json.gz` : `{"v":1,"generated":…,"ops":[opérateurs],"s":[[id, lat×1e5, lon×1e5, nom, adresse,
index opérateur, implantation, drapeaux, horaires, [[masque prises, kW, nombre]…]]…]}` — voir `scripts/build.py`.

Test local :

```bash
python3 scripts/build.py --static statique.csv --dynamic dynamique.csv --out public
```

# Train & Correspondances

[![tests](https://github.com/MerabtiAmar/train-et-correspondances/actions/workflows/tests.yml/badge.svg)](https://github.com/MerabtiAmar/train-et-correspondances/actions/workflows/tests.yml)
[![modèles](https://github.com/MerabtiAmar/train-et-correspondances/actions/workflows/nightly-model.yml/badge.svg)](https://github.com/MerabtiAmar/train-et-correspondances/actions/workflows/nightly-model.yml)

**Avant de réserver un train, savoir si la correspondance va tenir.** Le site calcule, pour chaque
trajet SNCF avec changement, le risque de rater le train suivant, à partir des retards réels
collectés chaque jour depuis le 16 novembre 2026. Il dit aussi ce qui se passe si on la rate.

**Site : https://train-correspondances.merabtiamar91.workers.dev/** ·
[Fiabilité des prévisions](https://train-correspondances.merabtiamar91.workers.dev/modeles) ·
[Données ouvertes (Hugging Face)](https://huggingface.co/datasets/AmarMerabti/train-correspondances-gtfs-rt)

Conçu et réalisé par **Amar Merabti**, data scientist ([profil LinkedIn](https://www.linkedin.com/in/amar-merabti-48938a338/)). Projet indépendant, non affilié à la SNCF.

| Un trajet avec correspondance | Un train par son numéro |
|---|---|
| ![Nantes → Strasbourg : chaque trajet, le risque de rater la correspondance et le plan B](docs/img/trajet.png) | ![TGV 6703 : arrêts, retard en direct et ponctualité à chaque gare](docs/img/train.png) |

## Ce que fait le site

- **Recherche de trajets** dans le navigateur (algorithme RAPTOR) : tous les trains SNCF (TGV,
  OUIGO, Intercités, TER), changements de gare à pied, en métro ou en RER en Île-de-France,
  recherche par ville (« Paris, toutes les gares ») ou par gare.
- **Risque de chaque correspondance**, en mots simples (« ratée 1 fois sur 15 ») : le jour même
  d'après les retards en direct et les alertes SNCF, avant d'après les correspondances semblables
  des dernières semaines. Plan B si on la rate et temps perdu en moyenne.
- **Ponctualité de chaque train à chaque gare**, en 10 points (une arrivée sur 10 par point).
- **Page par train**, export vers l'agenda (.ics, Google Agenda).
- **Contrôle public de la qualité** : chaque nuit, le site compare ce qu'il annonçait à ce qui
  s'est passé, sur un jour que les modèles n'ont pas vu.

## Architecture (0 € d'infrastructure)

```mermaid
flowchart LR
  A["Flux temps réel SNCF<br/>GTFS-RT, toutes les 2 min"] --> B["Collecteur Python<br/>VM Oracle Always Free, Docker"]
  B -->|"Parquet quotidien, ODbL"| C[("Archive publique<br/>Hugging Face")]
  C --> D["Chaque nuit, GitHub Actions<br/>contrôle, réentraînement LightGBM,<br/>horaires, ponctualité"]
  D -->|"modèles et horaires en JSON"| E["Site statique<br/>Cloudflare"]
  A -->|"retards en direct"| F["Navigateur : recherche RAPTOR,<br/>modèles exécutés en JavaScript"]
  E --> F
```

- **Collecte** : le flux ne couvre que l'heure qui vient, donc chaque jour non archivé est perdu.
  Le collecteur réduit les données à la source (une ligne par train, arrêt et jour), tourne avec
  CPU, mémoire et disque plafonnés, sans port ouvert, et publie une archive par jour.
- **Modèles** : LightGBM entraîné en Python, exporté en arbres JSON et évalué à l'identique en
  JavaScript (tests de parité Python / JS) ; calibration isotonique par validation croisée.
- **Site** : aucune donnée personnelle ne quitte le navigateur ; pas de serveur applicatif.

## Résultats (au 14 décembre 2026, 28 jours archivés)

| Question | Résultat | Détails |
|---|---|---|
| Les données sont-elles complètes ? | Retard final connu pour 100 % des TGV INOUI, 99,9 % des OUIGO et Intercités, 99,5 % des TER prévus | [bilan](docs/experiments/2026-12-14-four-week-review.md) |
| Risque de correspondance, le jour même | AUC 0,90 à 0,91 sur des jours jamais vus, écart de calibration 0,9 à 1,6 point | [ADR 0014](docs/decisions/0014-alerts-in-same-day-model.md) |
| Risque de correspondance, à la réservation | Brier meilleur de 3,2 % que la table de taux, 10 nuits sur 10 | [bilan](docs/experiments/2026-12-14-four-week-review.md) |
| Retard d'un train, à la réservation | LightGBM ne fait que +2 à +3 % de mieux que l'historique du train (objectif : +10 %) : non publié, le site montre la ponctualité observée | [ADR 0016](docs/decisions/0016-train-punctuality-per-station.md) |

Chaque choix non évident a sa note de décision dans [docs/decisions/](docs/decisions/) (20 notes),
chaque expérience son compte rendu dans [docs/experiments/](docs/experiments/), y compris celles
qui n'ont rien donné (prévisions météo, par exemple).

## Technologies

Python 3.12, uv, httpx, gtfs-realtime-bindings, pyarrow, polars, LightGBM, pytest, ruff ;
JavaScript sans framework (modules ES) ; Docker ; GitHub Actions ; Cloudflare ; Hugging Face.

## Lancer le projet

```
uv sync
uv run pytest -q                                  # 190 tests, hors ligne
uv run ruff check --fix . && uv run ruff format .
cp .env.example .env                              # puis le compléter
uv run python -m tc                               # collecteur (RUN_FOR_MINUTES=10 pour un essai)
```

- Avancement : [PROGRESS.md](PROGRESS.md) · plan : [docs/PLAN.md](docs/PLAN.md)
- Schémas des données : [docs/DATA.md](docs/DATA.md) · déploiement : [docs/DEPLOY.md](docs/DEPLOY.md)
- Règles de design du site : [docs/DESIGN.md](docs/DESIGN.md)

## Données et licences

Données SNCF Voyageurs, licence ODbL. L'archive des retards constituée par ce projet est publiée
sous la même licence sur [Hugging Face](https://huggingface.co/datasets/AmarMerabti/train-correspondances-gtfs-rt).

Les temps de traversée de l'Île-de-France (`site/geo/idf-*.json`) contiennent des informations des
[horaires prévus des transports en commun d'Île-de-France (GTFS Datahub)](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/offre-horaires-tc-gtfs-idfm),
mises à disposition aux conditions de la [Licence Mobilités](https://cloud.fabmob.io/s/eYWWJBdM3fQiFNm) ;
ces fichiers dérivés sont publiés sous la même licence.

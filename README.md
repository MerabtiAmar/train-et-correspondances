# Train & Correspondances

Predict, before booking, the probability that a French train is late or cancelled and that a
rail connection holds, as calibrated probabilities.

Données SNCF Voyageurs, licence ODbL.

The site's Île-de-France crossing times (`site/geo/idf-*.json`) contain information from the
[planned timetables of Île-de-France public transport (GTFS Datahub)](https://prim.iledefrance-mobilites.fr/fr/jeux-de-donnees/offre-horaires-tc-gtfs-idfm),
made available under the [Licence Mobilités](https://cloud.fabmob.io/s/eYWWJBdM3fQiFNm);
those derived files are published under the same licence.

This repository currently holds **Phase 0: the GTFS-RT collector**. The real-time feed only covers
the next 60 minutes, so every day that is not archived is lost: the collector polls Trip Updates
and Service Alerts every 2 minutes, reduces them at source, and publishes one daily archive to a
public Hugging Face dataset (share-alike, as required by the ODbL).

- Status and next step: [PROGRESS.md](PROGRESS.md)
- Data schemas and keys: [docs/DATA.md](docs/DATA.md)
- Site: https://train-correspondances.merabtiamar91.workers.dev/ (journeys and connection risk; page per
  train `/train?n=<number>`, calendar export)
- Model monitoring (updated on every retrain): https://train-correspondances.merabtiamar91.workers.dev/modeles.html
- Deploy on the Oracle VM (French): [docs/DEPLOY.md](docs/DEPLOY.md)
- Plan: [docs/PLAN.md](docs/PLAN.md); decisions: [docs/decisions/](docs/decisions/)

## Develop

```
uv sync
uv run pytest -q
uv run ruff check --fix . && uv run ruff format .
cp .env.example .env        # then edit
uv run python -m tc         # run the collector (RUN_FOR_MINUTES=10 for a short test)
```

Independent project, not affiliated with SNCF.

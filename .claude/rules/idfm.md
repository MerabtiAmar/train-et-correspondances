# Île-de-France Mobilités (IDFM) GTFS: verified facts (2026-12-01)

- Static GTFS of the whole Île-de-France network (metro, RER, Transilien, tram, bus):
  `https://data.iledefrance-mobilites.fr/explore/dataset/offre-horaires-tc-gtfs-idfm/files/a925e164271e4bca93433756d6a340d1/download/`
  -> `IDFM-gtfs.zip`, 151 MB zipped, 1.3 GB unzipped (stop_times.txt 1.0 GB, shapes 132 MB,
  trips 62 MB, object_codes_extension 103 MB). Plain GET, no account.
- Licence (dataset metadata, API v2 `license`): **Licence Mobilités**, not ODbL (older IDFM docs
  say ODbL). Text: https://cloud.fabmob.io/s/eYWWJBdM3fQiFNm (V 03.02.2021, read 2026-12-01).
  Obligations for us: reuse compatible with public mobility policy (5.2); public use of a result
  must say "Contient des informations de <dataset + link>, présentement mises à disposition aux
  conditions de la « Licence Mobilités » <link>" (5.4); derived databases used publicly keep the
  same licence (5.5) and their content or method must be available for free online (5.8). The
  licensor may require identification (4.1): the download is anonymous today. Updated about
  twice a week; covers the next ~3-4 weeks.
- Rail modes on a weekday (2026-12-02): route_type 1 metro 16 routes / 11 814 trips, 2 RER +
  Transilien 24 routes / 5 247 trips, 0 tram 17 routes / 6 316 trips, 7 funicular 1 / 1 110 trips;
  490 087 stop_times rows, 1 915 distinct stop points. About 4x the national SNCF day timetable.
- No UIC codes: object_codes_extension holds NeTEx / source ids only. Match IDFM stop areas to SNCF
  UIC stations by coordinates and name.
- Has transfers.txt (from_stop_id, to_stop_id, transfer_type, min_transfer_time) and pathways.txt.
- The national SNCF GTFS used by the site has no Transilien / RER trains (categories: ICE,
  INTERCITES, INTERCITES de nuit, Lyria, OUIGO, TGV INOUI, Train, Train TER, TramTrain); 64 of its
  stations lie in the Île-de-France area.
- Real time for IDF needs the PRIM API (free account + token held by the owner): not used.

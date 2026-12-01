# Île-de-France Mobilités (IDFM) GTFS: verified facts (2026-12-01)

- Static GTFS of the whole Île-de-France network (metro, RER, Transilien, tram, bus):
  `https://data.iledefrance-mobilites.fr/explore/dataset/offre-horaires-tc-gtfs-idfm/files/a925e164271e4bca93433756d6a340d1/download/`
  -> `IDFM-gtfs.zip`, 151 MB zipped, 1.3 GB unzipped (stop_times.txt 1.0 GB, shapes 132 MB,
  trips 62 MB, object_codes_extension 103 MB). Plain GET, no account.
- Licence: ODbL according to IDFM's own GTFS documentation and the Mobility Database entry
  (not yet read on the dataset page itself: confirm before publishing derived data). Updated about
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

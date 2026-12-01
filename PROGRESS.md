# Progress

## Status
Phase 0: collector **in production** since 2026-11-16 on its own Always Free VM `tc-collector`
(E2.1.Micro, 952 MB + 2 GB swap, Docker), `ssh tc-vm`. Family VM `siwel-turn` untouched, off-limits.
Health 2026-12-01: 15 days uploaded (11-16 -> 11-30, ~17 MB/day), 0 restart, 0 OOM, no error;
memory peak 462 MB / 768 MB over two weeks (watch it; ADR 0005 predicted 335 MB on Windows).
Data audit 2026-12-01 (details in docs/DATA.md and .claude/rules/gtfs-rt.md):
- collection: 720/720 polls per day, ~719 distinct snapshots, no gap, 1-2 empty cycles per night;
- the feed lists **all** trains (80 % of rows at 0 s); vs static schedule: TGV/OUIGO/Intercités/
  Lyria/ICE 100 %, TER trains 99.5 %, TER buses partial; ~12 k trains and ~100 k rows per weekday;
- labels are realised delays: 99.4 % of stops observed up to or after the passage, delay always set;
- cancellations: 300-500 trains/weekday CANCELED; alerts: cause/effect useless, French text usable.
`uv run pytest -q`: 99 passed; ruff clean.

## Next
1. Phase 1 labelling table (one row per train run x stop: planned time, realised delay, cancelled),
   coverage dashboard; the 4-week gate (>= 90 % TGV/IC labelled) can be checked mid-December.
2. Phase 0: interview guide + waiting-list page (owner runs the interviews, Cloudflare account).
3. Optional hardening: HF token limited to this one dataset.

## Open questions
- Memory peak 462 MB: find which step (compaction, static conversion, upload) if it keeps rising.
- Dry-run at `MAX_LOCAL_MB`: raw samples pause, reduced data keeps being written (ADR 0003). Kept.

## Decisions
ADRs 0001-0005 in `docs/decisions/`. Owner autonomy rule and VM layout in CLAUDE.md.

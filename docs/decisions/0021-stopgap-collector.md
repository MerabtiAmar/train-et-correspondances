# 0021 Stopgap collector on GitHub Actions while the VM cannot start

Date: 2026-12-19. Status: temporary, remove when the VM collects again.

## Context
On 2026-12-17 Oracle announced a maintenance move of `tc-collector` (unstable host). A Console
reboot did nothing; a Stop then Start was refused (429, then "Out of host capacity") for two days.
E2.1.Micro cannot change fault domain, and both Always Free micro slots are taken (tc-collector,
siwel-turn). About 43 h of real-time data were lost (2026-12-17 19:40 UTC to 12-19 ~15:00 UTC).
Lesson: never stop an Always Free VM to "move" it; let Oracle's own migration run.

## Decision
Run the unchanged collector (`python -m tc`, dry run) on GitHub Actions, free for public repos:
`.github/workflows/stopgap-collector.yml` runs 330 min jobs, one at a time (concurrency group).
Measured 12-20 to 12-26: the hourly schedule alone fired up to 3 h late, 4 464 of 5 040 polls done
(89 %, 78 % on the worst day). Since 12-27 each successful job queues the next one itself.
`scripts/stopgap_collect.sh` saves `data/` (with `.state`) as an asset of the pre-release
`stopgap-data` every 15 min and restores it at the next start; the collector resumes the current
hour file. Release assets, not git commits: no push events (no Cloudflare builds), no history bloat.
Upload to the new asset first, delete the old one after; a failed restore stops the run.

## Consequences
- No Hugging Face upload from GitHub (no token there): once the VM is back, move the saved days
  into its `data/` (fetched with git/gh on the VM) so its uploader sends them, then delete the
  release, the workflow and the script.
- GitHub's terms limit Actions to work tied to the repository's project; a temporary collector
  for the project's own open dataset is within that, a permanent one would not be.

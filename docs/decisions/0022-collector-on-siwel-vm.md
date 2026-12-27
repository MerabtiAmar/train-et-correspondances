# 0022 The collector moves to the former call VM (siwel-turn)

Date: 2026-12-27. Status: accepted (owner's decision).

## Context
`tc-collector` has been stopped since 2026-12-17 and Oracle has no capacity to start it (ADR 0021).
The owner no longer uses the family calls served by `siwel-turn` (same shape: E2.1.Micro, 1 GB,
Ubuntu 22.04, running) and lifted the rule that kept it off-limits.

## Decision
Run the collector on `siwel-turn` (`ssh siwel-vm`). `coturn` and `siwel-push` are stopped and
disabled, not removed: their files stay, one `systemctl enable --now` brings them back. The two
uses do not fit together in 1 GB, so `scripts/vm.sh` refuses to install while either is on.
Rejected: deleting both VMs and starting again. A new VM needs the capacity Oracle refuses today,
and the disk of `tc-collector` holds the only copy of 2026-12-17.

## Consequences
- Never stop or terminate either VM from the Console.
- The stopgap on GitHub keeps running until the new VM has uploaded its first days.
- If `tc-collector` starts again it would collect and upload too: stop its container first.

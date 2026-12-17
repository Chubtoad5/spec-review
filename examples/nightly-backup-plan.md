# Plan: back up the photo server every night

**Status:** draft

This example shows what a review page can do. Register it with `spec-review link examples/nightly-backup-plan.md`.

## Goal

Lose no more than one day of photos if the server's disk fails.

## Approach

1. Make a full copy of `/srv/photos` on the backup disk at 01:00 every night. Only write to a disk named
   `PHOTO-BACKUP`.
2. If the disk isn't in USB slot 2, look for it in the other USB slots. If it isn't in any of them, skip that night and
   count it as a failed backup.
3. Send an email when a backup fails, every night until one works. Send nothing when it works.
4. Run a separate service, `photo-backup-prune`, every Sunday right after that night's backup succeeds. It deletes old
   copies and keeps 7 daily and 4 weekly ones.
5. Restore one random folder each month and compare it with the original.

| What | Size today | Growth |
|---|---|---|
| Photos | 120 GB | 5 GB a month |
| 11 full copies | 1.3 TB | 55 GB a month |
| Backup disk | 2 TB | |

## Before we start

- [x] Backup disk is plugged in (USB slot 2)
- [ ] Backup disk is named `PHOTO-BACKUP`
- [x] Backup tool is installed

## Open questions, round 5

- [ ] **Q9: The disk fills up in about a year.** Send a warning email once less than 300 GB is free, about five months
  before it's full.
- [ ] **Q10: Who does the monthly restore test?**
  - (x) The server does it, and sends an email if any file differs
  - ( ) You do it by hand, and the server sends a reminder
- [ ] **Q11: Fire and theft.** The backup disk sits next to the server, so this plan doesn't cover losing both. Say so
  under Goal, and leave an off-site copy for later.

## Decisions

### Round 4

- **Q6: Making the copies fit.** Keep 7 daily and 4 weekly full copies. This replaces Q1.
- **Q7: Finding the right disk.** Only use a disk named `PHOTO-BACKUP`.
- **Q8: Repeated failures.** Send an email every night until a backup works.

### Round 3

- **Q2: Failed backups.** Send an email when a backup fails, and nothing when it works.
- **Q4: Weekly clean-up.** It runs on Sunday, right after that night's backup succeeds.
- **Q5: Backup disk missing.** Look in the other USB slots first, then skip the night.

### Round 2

- **Q1: How long we keep copies.** 14 daily and 8 weekly.
- **Q3: Time of day.** Run at 01:00, not 02:00.

# Plan: back up the photo server every night

**Status:** draft

This example shows what a review page can do. Register it with `spec-review link examples/nightly-backup-plan.md`.

## Goal

Lose no more than one day of photos if the server's disk fails.

## Approach

1. Copy `/srv/photos` to the backup disk at 01:00 every night.
2. Run a separate service, `photo-backup-prune`, once a week. It deletes old copies and keeps 14 daily and 8 weekly
   ones.
3. Restore one random folder each month and compare it with the original.

| What | Size today | Growth |
|---|---|---|
| Photos | 120 GB | 5 GB a month |
| Backup disk | 2 TB | |

## Before we start

- [x] Backup disk is plugged in (USB slot 2)
- [x] Backup tool is installed

## Open questions

- [x] **Q1: How long do we keep copies?**
  - (x) 14 daily and 8 weekly: covers a mistake found two months later
  - ( ) 7 daily: smallest, but only covers a week
  - ( ) Everything: fills the disk in about two years
- [ ] **Q2: Failed backups.** Send an email when a backup fails, and nothing when it works.
- [x] **Q3: Time of day.** Run at 02:00, when nobody uses the server.
- [ ] **Q4: When does the weekly clean-up run?**
  - (x) Sunday, right after that night's backup succeeds: never deletes old copies when the new one failed
  - ( ) Sunday at 03:00, whatever happened to the backup: simpler, but it can run after a failed backup
- [ ] **Q5: Backup disk missing.** If the disk isn't in USB slot 2 at 01:00, skip that night and report a failed backup.

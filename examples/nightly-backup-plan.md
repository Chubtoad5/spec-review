# Plan: back up the photo server every night

**Status:** draft

This example shows what a review page can do. Register it with `spec-review link examples/nightly-backup-plan.md`.

## Goal

Lose no more than one day of photos if the server's disk fails.

## Approach

1. Copy `/srv/photos` to the backup disk at 01:00 every night.
2. If the disk isn't in USB slot 2, look for it in the other USB slots. If it isn't in any of them, skip that night and
   count it as a failed backup.
3. Send an email when a backup fails, and nothing when it works.
4. Run a separate service, `photo-backup-prune`, every Sunday right after that night's backup succeeds. It deletes old
   copies and keeps 14 daily and 8 weekly ones.
5. Restore one random folder each month and compare it with the original.

| What | Size today | Growth |
|---|---|---|
| Photos | 120 GB | 5 GB a month |
| Backup disk | 2 TB | |

## Before we start

- [x] Backup disk is plugged in (USB slot 2)
- [x] Backup tool is installed

## Open questions, round 4

- [ ] **Q6: The copies won't fit.** Keeping 14 daily and 8 weekly copies means 22 full copies of 120 GB, about 2.6 TB.
  The disk holds 2 TB. How do we make them fit?
  - (x) Store only the files that changed since the last copy: 22 copies take little more than one
  - ( ) Keep 7 daily and 4 weekly full copies: about 1.3 TB, but full again in about a year
  - ( ) Buy a 4 TB disk: no change to the plan, but costs money
- [ ] **Q7: Which disk is the right one?** The backup now looks in every USB slot, so it must not write to someone
  else's disk.
  - (x) Only use a disk named `PHOTO-BACKUP`: simple, and you name the disk once
  - ( ) Only use this one disk, by its serial number: strictest, but a replacement disk needs a settings change
- [ ] **Q8: Repeated failures.** If backups keep failing, send an email every night until one works.

## Decisions

### Round 3

- **Q2: Failed backups.** Send an email when a backup fails, and nothing when it works.
- **Q4: Weekly clean-up.** It runs on Sunday, right after that night's backup succeeds.
- **Q5: Backup disk missing.** Look in the other USB slots first, then skip the night.

### Round 2

- **Q1: How long we keep copies.** 14 daily and 8 weekly.
- **Q3: Time of day.** Run at 01:00, not 02:00.

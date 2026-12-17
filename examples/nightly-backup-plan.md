# Plan: back up the photo server every night

**Status:** draft

This example shows what a review page can do. Register it with `spec-review link examples/nightly-backup-plan.md`.

## Goal

Lose no more than one day of photos if the server's disk fails.

## Approach

1. Copy `/srv/photos` to the backup disk at 02:00 every night.
2. Delete old copies once a week.
3. Restore one random folder each month and compare it with the original.

| What | Size today | Growth |
|---|---|---|
| Photos | 120 GB | 5 GB a month |
| Backup disk | 2 TB | |

## Before we start

- [ ] Backup disk is plugged in
- [x] Backup tool is installed

## Open questions

- [ ] **Q1: How long do we keep copies?**
  - (x) 14 daily and 8 weekly: covers a mistake found two months later
  - ( ) 7 daily: smallest, but only covers a week
  - ( ) Everything: fills the disk in about two years
- [ ] **Q2: Failed backups.** Send an email when a backup fails, and nothing when it works.
- [x] **Q3: Time of day.** Run at 02:00, when nobody uses the server.

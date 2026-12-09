# Filesterr uploader earnings, computed by Linksterr

**Source of truth:** `linksterr/docs/PARTNER_API.md`, section "Uploader earnings". This file records the Filesterr side.

## The model (owner decisions, 2026-12-09)

- Uploaders earn from the **promoted campaigns shown on their file's download gate**, exactly like Linksterr
  creators. A download by itself earns nothing.
- **Shared bounty cards.** A Filesterr visitor is worth what a Linksterr visitor is worth: the unified
  valuation (20% visitor / 30% Follow tap / 50% real follow). It is paid from the same campaign day budget.
  There is no separate "uploader share".
- **Premium** (premium/pro/promax) earns × `premium_multiplier` from `GET partner/rates/` (1.8 today).
  Marketing copy must be computed from that endpoint, never hard-coded.
- **Shadow first.** Every response says `"live": false` until Linksterr sets `PARTNER_EARNINGS_PAY_SINCE`.
  While live is false: store rows, show no balances, pay nothing.
- **Only placement `download` earns.** An event carries `owner: ""` in four cases:
  - the upload gate;
  - files without an account owner;
  - the logged-in owner viewing their own file;
  - the browser that uploaded the file (`File.uploader_device`).

## What Filesterr does (apps/promoted/linksterr.py)

- **Ids.** Every event of an exposure carries the same `owner`, `file`, `device`, `ip` and `plan`.
  - Ids are `HMAC-SHA256(key, "kind:value")[:32]`; key = `FILESTERR_ID_SALT`, or derived from `SECRET_KEY` when unset.
  - The IP id is keyed with the impression's UTC day, so it rotates daily.
  - The key lives only in Filesterr's env and is never sent.
- **Dwell.**
  - FollowGate measures visible seconds on the download page and beacons `POST /api/v1/gate/dwell/`:
    once at about 5.5 s, then on hide or leave.
  - The backend keeps one value per UTC day (`PromotedExposure.dwell_sec` / `dwell_at`).
  - It sends `{"type": "dwell", "id": "fx<pk>:dwell:<day>", "seconds"}` once the value is ≥ 5 s.
  - Events are immutable on Linksterr, so a shorter value is never sent.
- **Id map.** `PartnerIdMap` stores hash → user/file. It is written before each push, so pulled rows can be joined back.
- **Earnings pull.** `pull_earnings()` calls `GET partner/earnings/?date=`; the query string is part of the signed path.
  - It pulls today, yesterday, the day before (which turns final at day + 2), and any day still pending locally.
  - It upserts `UploaderEarning` on Linksterr's key `(date, owner, file, country, campaign, premium)`.
  - On a pending day, it deletes rows that Linksterr no longer returns.
  - It never rewrites a final day.
  - Rows without an owner are not stored.
- **Cron.** The existing `sync_linksterr` task (cron-job.org) now also pulls earnings when the salt is set:
  mirror campaigns, push events, pull earnings. `python manage.py sync_linksterr --earnings` runs only the pull.

## To do before live

- **Linksterr phase 2:**
  - `POST partner/payout-review/`;
  - Linksterr's own allocation counting partner value in the shared budget.
- **Filesterr:**
  - balance = Σ final rows − Σ open/paid payout requests;
  - `PayoutRequest` with Linksterr's methods and thresholds ($5 free, $2 Premium);
  - earnings dashboard and bounty cards per file (`GET partner/bounties/?owner=`);
  - "Premium earns 1.8×" copy from `GET partner/rates/`.
- **Env (Render, Filesterr backend):** nothing new. The id key is derived from `SECRET_KEY`.
  `FILESTERR_ID_SALT` is an optional override. Do not rotate either one casually: every id changes.

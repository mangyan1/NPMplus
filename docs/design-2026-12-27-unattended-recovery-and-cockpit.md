# Unattended Recovery & Cockpit — Design Spec

Date: 2026-12-27 · Status: **accepted** (owner delegated decisions: "do what you think is best")
Owner rules in force: no new PRs on this fork — everything lands directly on `develop`; eval VM (192.168.1.179) is the verification box; wipes stay owner-gated.

## Problem

`setup-npmplus.sh` self-heal (`revert()` to the last-good snapshot) is only reachable when the
safe-update wrapper's *own update* breaks a previously-healthy stack. The wrapper's pre-flight
(L4010–4048) `exit 1`s on an already-unhealthy box, so **nothing heals a stack that was already
down** when the monthly cron fired. `run_restore()` (daily archives) is manual `--restore` +
typed-word only. Today's real crash-loop (pinned broken digest → restart storm) had no
unattended recovery path.

## Decisions (agent picks, owner may veto during polish)

1. **Tier-3 autonomy:** last-good restore is destructive (rewinds data). Default
   `NPMPLUS_AUTO_RESTORE=off`; the typed-word gate stays. Opt-in per machine via
   `/etc/npmplus/watchdog.conf` flips tier 3 non-interactive *for the watchdog only*.
2. **Alerts at ladder end:** always `logger -p daemon.err -t npmplus-watchdog` + audit log line;
   additionally POST one line to `NPMPLUS_ALERT_URL` (ntfy topic or generic webhook) when set.
   Default empty → no outbound traffic.
3. **Scope:** full cockpit, phased. Phase A (this spec's plan 1) = bash recovery ladder,
   shippable alone. Phase B = Textual cockpit: status + recovery tabs first (read-mostly,
   reuses watchdog state/audit as data source), wizard-as-PTY-wrapper last ("polish later").
   The cockpit **wraps** the installer (keystrokes → stdin; ladder actions → the same
   scripts' flags) — no product logic moves to Python, all `tests/installer-recovery.py`
   literal-extraction contracts stay valid.

## Architecture (Phase A)

New top-level mode `bash $SETUP --watchdog`, run every 5 min by a new
`/usr/local/bin/npmplus-watchdog` + `/etc/cron.d/npmplus-watchdog` (pattern:
`npmplus-crowdsec-heal`, written ~L4354/4528). The installer body already owns the needed
primitives (`pin_image`, `set_compose_service_image`, `wait_for_npmplus_healthy`); the watchdog
function lives with them and dispatches **after** those definitions (the top `case` may not call
them — parse-time ordering).

Probe semantics intentionally mirror the wrapper's `check()` (services running+healthy, :443
listening, admin API `"status":"OK"`, conditional :7422 AppSec, conditional LAPI keys when the
crowdsec service exists). Duplication across the two scripts is deliberate; a contract test
compares both against one golden fragment so they cannot drift.

### Ladder

State in `/var/lib/npmplus-watchdog/` (`fail-count`, `last-escalation` epoch); audit lines
`<ts> WATCHDOG tier=N action=X result=Y detail=Z` appended to `/var/log/npmplus-watchdog.log`.

0. Guard: `NPMPLUS_WATCHDOG=on` (default), compose file exists (uninstalled box → exit 0),
   uptime > 900 s (boot-guard owns first 15 min), probe healthy → reset count, log only the
   recovery *transition*.
1. Count failures; escalate only at `NPMPLUS_WATCHDOG_THRESHOLD` (default 3) consecutive runs
   and never inside a 1800 s cooldown. Escalation holds `flock -n /run/lock/npmplus-maintenance.lock`
   (contended = an update is running → stay quiet).
2. **Tier 1** `docker compose up -d --force-recreate` (pinned digests unchanged) → wait healthy.
3. **Tier 2** re-pin: per service, strip `@sha256:…` from its image ref, `docker pull` the
   channel, `pin_image` + `set_compose_service_image`, `up -d` → wait healthy. Services with an
   unpinned/custom ref (no `@sha256`) are left untouched. This is the tier that heals
   *today's* class of failure (box pinned to a broken digest; the channel head is fixed).
4. **Tier 3** only if `NPMPLUS_AUTO_RESTORE=on` **and** `/var/backups/npmplus-last-good/complete`:
   `NPMPLUS_WATCHDOG_REVERT=1 /usr/local/bin/npmplus-safe-update` — a new early branch in the
   wrapper that skips pre-flight/update, sets `BACKUP=$LAST_GOOD` and reuses `revert()`
   verbatim (zero rollback-logic duplication). Gate is re-checked inside the wrapper branch,
   not just in the caller.
5. **Tier 4** everything else: alert (decision 2), keep the fail count so the next cooldown
   expiry can try once more; never blind-mutate.

Config `/etc/npmplus/watchdog.conf` (0600, written with defaults if absent; existing file is
never overwritten): `NPMPLUS_WATCHDOG=on`, `NPMPLUS_WATCHDOG_THRESHOLD=3`,
`NPMPLUS_AUTO_RESTORE=off`, `NPMPLUS_ALERT_URL=`.

### Known accepted risks

- AUTO_RESTORE=on rewinds data since last-good (mitigated: off by default; last-good is rebuilt
  after every successful update/health, so the window is usually small).
- Tier 2 changes digests during an incident (that is the point; the old broken digest remains
  in the previous snapshot dir).
- Watchdog escalations must interleave with a concurrent safe-update run — lock makes one of
  them abstain, and cron timing drift is the only arbiter. Acceptable.

## Phase B sketch (plan 2 — written after A ships)

`cockpit/` Python package: one Textual app, tabs Status / Recovery / (later) Install wizard.
Status reads `docker compose ps`, watchdog state/audit, backup dir listing. Recovery shows the
ladder live from the audit log; tier actions invoke the same scripts (`--watchdog --force`,
typed-word gate for restore). Wizard = spawn installer in a PTY, mirror output, native input
widgets piping to stdin. Distribution: `--install-cockpit` flag pip-installs textual into a
dedicated venv; default off (zero new deps on proxy boxes until opted in).

## Verification bar

- `pytest tests/` green locally (CI budget dead → local gate, standing rule).
- Eval VM: induce a crash-loop (pin a bad digest), watch tiers 1→2 heal unattended via cron;
  tier 3 refuses while gated; audit lines correct; then 32/32 dashboard suite stays green.

"""Watchdog recovery-ladder contract tests: probe, failure state machine, tiers.

Structural twin of tests/safe-update-recovery.py: fixture root, fake host tools,
the watchdog chunk extracted verbatim from setup-npmplus.sh and run under bash.
"""

import fcntl
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


INSTALLER = (Path(__file__).resolve().parents[1] / "setup-npmplus.sh").read_text()

FAKE_DOCKER = r"""#!/bin/bash
set -eu
printf '%s\n' "$*" >>"$FIXTURE_ROOT/docker.calls"
if [[ $1 == compose ]]; then
  case "$*" in
    *'config --services'*) cat "$FIXTURE_ROOT/services.list" ;;
    *'ps -a -q'*|*'ps -q'*) echo fixture-cid ;;
    *' up -d'*)
      if [[ $FIXTURE_CASE == tier1-heals ]] || { [[ $FIXTURE_CASE == tier2-heals ]] && [[ -e "$FIXTURE_ROOT/pull.calls" ]]; }; then
        rm -f "$FIXTURE_ROOT/unhealthy"
      fi ;;
  esac
elif [[ $1 == inspect ]]; then
  case "$*" in
    *State.Health.Status*) [[ -e "$FIXTURE_ROOT/unhealthy" ]] && echo unhealthy || echo healthy ;;
    *State.Status*) [[ -e "$FIXTURE_ROOT/unhealthy" ]] && echo exited || echo running ;;
  esac
elif [[ $1 == pull ]]; then
  printf '%s\n' "$2" >>"$FIXTURE_ROOT/pull.calls"
  [[ $FIXTURE_CASE != pull-fails ]] || exit 1
elif [[ $1 == image ]]; then
  echo "x/npmplus@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
fi
"""

# Every core probe decision the wrapper check() makes that applies to containers
# (the host-firewall-bouncer block is deliberately NOT ladder-relevant).
SHARED_PROBE_CORE = [
    'config --services',
    '{{.State.Status}}',
    "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
    '[[ "$state" == "running" ]]',
    '[[ "$health" == "none" || "$health" == "healthy" ]]',
    'exec 3<>/dev/tcp/127.0.0.1/443',
    '"status"[[:space:]]*:[[:space:]]*"OK"',
    'exec 3<>/dev/tcp/127.0.0.1/7422',
    'cscli lapi status',
]


def watchdog_chunk():
    match = re.search(r"^wait_for_npmplus_healthy\(\).*?^run_watchdog\(\).*?^\}\n", INSTALLER, re.M | re.S)
    if match is None:
        raise AssertionError("watchdog section (wait_for_npmplus_healthy..run_watchdog) not found in setup-npmplus.sh")
    return match.group(0)


class WatchdogHarness(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="npmplus-watchdog-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path in ["opt/npmplus/crowdsec", "var/lib", "var/log", "run/lock", "bin", "etc/npmplus"]:
            (self.root / path).mkdir(parents=True, exist_ok=True)
        self.case = "tier1-heals"
        self.extra_services = False
        self.compose = self.root / "opt/npmplus/compose.yaml"
        self.state_dir = self.root / "var/lib/npmplus-watchdog"
        self.log = self.root / "var/log/npmplus-watchdog.log"
        (self.root / "services.list").write_text("npmplus\n")
        self.write_tool("sleep", "#!/bin/sh\ncase ${1:-} in 1|1.0) exit 0 ;; *) exec /usr/bin/sleep \"$1\" ;; esac\n")
        self.write_tool("timeout", """#!/bin/bash
if [[ ${1:-} == 3 && ${2:-} == bash ]]; then [[ ! -e "$FIXTURE_ROOT/unhealthy" ]] && exit 0 || exit 1; fi
exec /usr/bin/timeout "$@"
""")
        self.write_tool("curl", """#!/bin/sh
case "$*" in *--data-raw*) printf '%s\\n' "$*" >>"$FIXTURE_ROOT/alert.calls"; exit 0 ;; esac
[[ -e "$FIXTURE_ROOT/unhealthy" ]] && exit 1
printf '{"status":"OK"}\\n'
""")
        self.write_tool("logger", """#!/bin/bash
printf '%s\\n' "$*" >>"$FIXTURE_ROOT/logger.calls"
""")
        self.write_tool("watchdog-wrapper", """#!/bin/bash
printf 'revert=%s\\n' "${NPMPLUS_WATCHDOG_REVERT:-unset}" >>"$FIXTURE_ROOT/wrapper.calls"
exit "$WRAPPER_RC"
""")
        self.last_good = self.root / "var/backups/npmplus-last-good"
        (self.root / "var/backups").mkdir(exist_ok=True)
        (self.last_good).mkdir(exist_ok=True)
        self.wrapper_rc = "0"
        self.auto_restore = "off"
        self.alert_url = ""
        self.write_tool("docker", FAKE_DOCKER)

    def write_tool(self, name, code):
        path = self.root / "bin" / name
        path.write_text(code)
        path.chmod(0o755)

    def prep(self, compose=True):
        if compose:
            text = "services:\n  npmplus:\n    image: x/npmplus:latest@sha256:" + "a" * 64 + "\n"
            if self.extra_services:
                text += "  mycustom:\n    image: myimg:tag\n"
                (self.root / "services.list").write_text("npmplus\nmycustom\n")
            self.compose.write_text(text)
        script = self.root / "watchdog.sh"
        script.write_text(
            "#!/bin/bash\nset -uo pipefail\n"
            f'COMPOSE_FILE="{self.compose}"\nDATA_DIR="{self.root}/opt/npmplus"\n'
            + watchdog_chunk() + "\nrun_watchdog\n"
        )
        return script

    def run_watchdog(self, env_extra=None, compose=True):
        script = self.prep(compose=compose)
        env = {**os.environ, "PATH": str(self.root / "bin") + ":" + os.environ["PATH"],
               "FIXTURE_ROOT": str(self.root),
               "WATCHDOG_STATE_DIR": str(self.state_dir), "WATCHDOG_LOG": str(self.log),
               "WATCHDOG_CONF": str(self.root / "etc/npmplus/absent.conf"),
               "WATCHDOG_LOCK": str(self.root / "run/lock/npmplus-maintenance.lock"),
               "UPTIME_SECONDS": "99999", "FIXTURE_CASE": self.case,
               "NPMPLUS_WATCHDOG": "on", "NPMPLUS_WATCHDOG_THRESHOLD": "3",
               "NPMPLUS_AUTO_RESTORE": self.auto_restore, "NPMPLUS_ALERT_URL": self.alert_url,
               "WATCHDOG_LAST_GOOD": str(self.last_good), "WATCHDOG_WRAPPER": str(self.root / "bin/watchdog-wrapper"),
               "WRAPPER_RC": self.wrapper_rc}
        env.update(env_extra or {})
        result = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=30)
        return result.returncode, result.stdout + result.stderr

    def log_lines(self):
        return self.log.read_text() if self.log.exists() else ""

    def count(self):
        path = self.state_dir / "fail-count"
        return path.read_text().strip() if path.exists() else None

    def docker_calls(self):
        path = self.root / "docker.calls"
        return path.read_text() if path.exists() else ""


class WatchdogStateMachineTests(WatchdogHarness):
    def test_missing_compose_exits_quietly(self):
        code, out = self.run_watchdog(compose=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.log_lines(), "")

    def test_healthy_probe_resets_and_logs_only_transition(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        (self.state_dir / "fail-count").write_text("5\n")
        code, out = self.run_watchdog()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.count(), "0")
        lines = [l for l in self.log_lines().splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, self.log_lines())
        self.assertIn("recovered", lines[0])

    def test_failures_below_threshold_do_not_escalate(self):
        (self.root / "unhealthy").touch()
        for expected in ("1", "2"):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
            self.assertEqual(self.count(), expected)
        self.assertNotIn("tier=", self.log_lines())
        self.assertIn("probe 2/3", self.log_lines())

    def test_corrupt_state_counts_as_zero(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        (self.state_dir / "fail-count").write_text("not-a-number\n")
        (self.root / "unhealthy").touch()
        code, out = self.run_watchdog()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.count(), "1")

    def test_boot_grace_skips_probe_cycle(self):
        (self.root / "unhealthy").touch()
        code, out = self.run_watchdog({"UPTIME_SECONDS": "100"})
        self.assertEqual(code, 0, out)
        self.assertIsNone(self.count())
        self.assertEqual(self.log_lines(), "")

    def test_watchdog_off_is_a_no_op(self):
        (self.root / "unhealthy").touch()
        code, out = self.run_watchdog({"NPMPLUS_WATCHDOG": "off"})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.log_lines(), "")
        self.assertIsNone(self.count())


class WatchdogTierTests(WatchdogHarness):
    def test_threshold_fires_tier1_recreate_first(self):
        self.case = "tier1-heals"
        (self.root / "unhealthy").touch()
        for _ in range(3):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        self.assertIn("up -d --force-recreate", self.docker_calls())
        self.assertFalse((self.root / "pull.calls").exists(), "tier 2 must not run when tier 1 recovers")
        self.assertEqual(self.count(), "0")
        self.assertIn("tier=1 action=recreate result=recovered", self.log_lines())

    def test_tier2_repins_only_pinned_refs(self):
        self.case = "tier2-heals"
        self.extra_services = True
        (self.root / "unhealthy").touch()
        for _ in range(3):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        pulls = (self.root / "pull.calls").read_text().splitlines()
        self.assertEqual(pulls, ["x/npmplus:latest"])
        compose = self.compose.read_text()
        self.assertIn("x/npmplus:latest@sha256:" + "b" * 64, compose)
        self.assertIn("image: myimg:tag", compose)
        self.assertIn("tier=2 action=re-pin result=recovered", self.log_lines())
        self.assertEqual(self.count(), "0")

    def test_tier2_pull_failure_leaves_compose_untouched(self):
        self.case = "pull-fails"
        (self.root / "unhealthy").touch()
        for _ in range(3):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        compose = self.compose.read_text()
        self.assertIn("sha256:" + "a" * 64, compose)
        self.assertNotIn("sha256:" + "b" * 64, compose)
        self.assertIn("tier=2 action=re-pin result=failed", self.log_lines())

    def test_cooldown_suppresses_second_escalation(self):
        self.case = "never-heals"
        (self.root / "unhealthy").touch()
        for _ in range(5):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        self.assertEqual(self.docker_calls().count("up -d"), 2,
                         "one escalation may run force-recreate and up -d once each")
        self.assertIn("action=cooldown-suppressed", self.log_lines())
        self.assertEqual(self.count(), "5")

    def test_lock_contended_abstains_from_escalation(self):
        self.case = "never-heals"
        lock = self.root / "run/lock/npmplus-maintenance.lock"
        held = lock.open("a+")
        fcntl.flock(held, fcntl.LOCK_EX)
        self.addCleanup(held.close)
        (self.root / "unhealthy").touch()
        for _ in range(3):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        self.assertIn("result=lock-busy", self.log_lines())
        self.assertNotIn("up -d", self.docker_calls())


class WatchdogFinalTierTests(WatchdogHarness):
    def test_tier3_gated_and_alert_raised_when_auto_restore_off(self):
        self.case = "never-heals"
        self.alert_url = "http://127.0.0.1:9/"
        (self.root / "unhealthy").touch()
        for _ in range(3):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        log = self.log_lines()
        self.assertIn("tier=3 action=last-good-restore result=gated", log)
        self.assertIn("tier=4 action=alert result=raised", log)
        self.assertFalse((self.root / "wrapper.calls").exists())
        logger_calls = (self.root / "logger.calls").read_text()
        self.assertIn("daemon.err", logger_calls)
        self.assertIn("ladder exhausted", logger_calls)
        alerts = (self.root / "alert.calls").read_text().splitlines()
        self.assertEqual(len(alerts), 1, alerts)
        self.assertIn("--data-raw", alerts[0])
        self.assertIn("--max-time 10", alerts[0])

    def test_tier3_wrapper_revert_when_gates_open(self):
        self.case = "never-heals"
        self.auto_restore = "on"
        self.wrapper_rc = "0"
        (self.last_good / "complete").write_text("")
        (self.root / "unhealthy").touch()
        for _ in range(3):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        log = self.log_lines()
        self.assertIn("tier=3 action=last-good-restore result=recovered", log)
        self.assertNotIn("tier=4", log)
        self.assertEqual((self.root / "wrapper.calls").read_text().strip(), "revert=1")
        self.assertEqual(self.count(), "0")

    def test_tier3_wrapper_failure_falls_through_to_alert(self):
        self.case = "never-heals"
        self.auto_restore = "on"
        self.wrapper_rc = "1"
        (self.last_good / "complete").write_text("")
        (self.root / "unhealthy").touch()
        for _ in range(3):
            code, out = self.run_watchdog()
            self.assertEqual(code, 0, out)
        log = self.log_lines()
        self.assertIn("tier=3 action=last-good-restore result=failed", log)
        self.assertIn("tier=4 action=alert result=raised", log)
        self.assertEqual(self.count(), "3")


class WatchdogContractTests(unittest.TestCase):
    def test_probe_matches_wrapper_check_golden_fragment(self):
        probe = watchdog_chunk()
        wrapper = re.search(r"write_root_file /usr/local/bin/npmplus-safe-update 700 <<'EOF'\n(.*?)\nEOF",
                            INSTALLER, re.S).group(1)
        check = re.search(r"^check\(\) \{.*?^\}\n", wrapper, re.M | re.S).group(0)
        for line in SHARED_PROBE_CORE:
            self.assertIn(line, check, f"golden core line missing from wrapper check(): {line}")
            self.assertIn(line, probe, f"golden core line missing from watchdog probe: {line}")

    def test_default_config_block_written(self):
        # live-smoke regression: /etc/npmplus does not exist on existing boxes
        # and write_root_file mktemps inside the target directory
        self.assertIn("mkdir -p /etc/npmplus", INSTALLER)
        self.assertIn("[[ -f /etc/npmplus/watchdog.conf ]] ||", INSTALLER)
        self.assertIn("write_root_file /etc/npmplus/watchdog.conf 600", INSTALLER)
        for key in ("NPMPLUS_WATCHDOG=on", "NPMPLUS_WATCHDOG_THRESHOLD=3",
                    "NPMPLUS_AUTO_RESTORE=off", "NPMPLUS_ALERT_URL="):
            self.assertIn(key, INSTALLER)

    def test_cli_dispatch_shape(self):
        self.assertIn("--watchdog)", INSTALLER)
        self.assertIn("WATCHDOG_REQUESTED=1", INSTALLER)
        self.assertRegex(INSTALLER, r'if \[\[ "\$\{WATCHDOG_REQUESTED:-\}" == 1 \]\]; then\n\trun_watchdog\n\texit \$\?\nfi')


    def test_watchdog_cron_helper_installed(self):
        self.assertIn("write_root_file /usr/local/bin/npmplus-watchdog 755", INSTALLER)
        self.assertIn("--watchdog >>/var/log/npmplus-watchdog.log 2>&1", INSTALLER)
        self.assertIn("*/5 * * * * root /usr/local/bin/npmplus-watchdog", INSTALLER)
        self.assertIn("write_root_file /etc/cron.d/npmplus-watchdog 644", INSTALLER)

    def test_watchdog_snapshot_uninstall_doctor_coverage(self):
        self.assertEqual(INSTALLER.count("npmplus-crowdsec-heal npmplus-watchdog npmplus-collect-enforcement"), 2,
                         "watchdog helper must join both snapshot backup and restore loops")
        for path in ("/etc/cron.d/npmplus-watchdog", "/usr/local/bin/npmplus-watchdog",
                     "/var/log/npmplus-watchdog.log", "/var/lib/npmplus-watchdog"):
            self.assertIn(path, INSTALLER, f"uninstall/snapshot must reference {path}")
        self.assertIn("watchdog cron installed", INSTALLER)


if __name__ == "__main__":
    unittest.main()

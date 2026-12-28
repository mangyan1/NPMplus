"""Functional tests for the upgrade-time host detection pass (rc.7 audit B4/B5/B6).

Runs the shipped rootfs script with a scratch sqlite database and synthetic
alog log lines. Needs a host node with the built-in node:sqlite module (>= 22.5);
no docker, no root. The regenerate-once marker targets /data/nginx inside the
container, so outside it the pass must degrade to a warning, never a crash.
"""
from pathlib import Path
from datetime import datetime, timedelta, timezone
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "rootfs" / "usr" / "local" / "bin" / "npmplus-host-detection.mjs"


def _recent_stamp():
    # Relative on purpose: a hardcoded date slides out of the 7-day detection
    # window with the calendar and rots the fixture (installer-recovery.py's
    # stamp() computes the same way for the same reason).
    when = datetime.now(timezone.utc) - timedelta(days=1)
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    return f"{when.day:02d}/{months[when.month - 1]}/{when.year}:{when.hour:02d}:{when.minute:02d}:{when.second:02d} +0000"


RECENT = _recent_stamp()

NODE = shutil.which("node")
DOCKER_IMAGE = os.environ.get("NPMPLUS_TEST_NODE_IMAGE", "")


def node_supports_sqlite():
    if not NODE:
        return False
    out = subprocess.run([NODE, "--version"], capture_output=True, text=True).stdout
    major = out.strip().lstrip("v").split(".")[0] or "0"
    return major.isdigit() and int(major) >= 22


def node_runtime_available():
    return node_supports_sqlite() or (bool(DOCKER_IMAGE) and shutil.which("docker") is not None)


def alog_line(host, ua, content_type, when=RECENT):
    return (f'[{when}] {host}:443 10.0.0.5 0.123 "GET /x HTTP/2.0" 200 456 '
            f'"-" "{ua}" "-" "{content_type}"')


BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
API_UA = "curl/8.5.0"


@unittest.skipUnless(node_runtime_available(), "requires node >= 22 (node:sqlite) or NPMPLUS_TEST_NODE_IMAGE + docker")
class HostDetectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="npmplus-hostdetect-"))
        self.db = self.tmp / "database.sqlite"
        self.logs = self.tmp / "logs"
        self.logs.mkdir()
        conn = sqlite3.connect(self.db)
        conn.execute(
            "CREATE TABLE proxy_host (id INTEGER PRIMARY KEY, domain_names TEXT, "
            "enabled INTEGER, is_deleted INTEGER, npmplus_disable_crowdsec_appsec INTEGER)"
        )
        rows = [
            (1, json.dumps(["browser.test"]), 1, 0, 1),   # active browser traffic, wrongly exempted
            (2, json.dumps(["*.api.test"]), 1, 0, 0),     # wildcard host, real API traffic (B5)
            (3, json.dumps(["quiet.test"]), 1, 0, 1),     # operator exemption, no traffic in window (B4)
            (4, json.dumps(["off.test"]), 0, 0, 1),       # disabled host: never touched
        ]
        conn.executemany("INSERT INTO proxy_host VALUES (?,?,?,?,?)", rows)
        conn.commit()
        conn.close()
        lines = [
            alog_line("browser.test", BROWSER_UA, "text/html"),
            alog_line("sub.api.test", API_UA, "application/json"),
            alog_line("deep.sub.api.test", API_UA, "application/json"),  # two labels: must NOT match
        ]
        (self.logs / "access.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def flags(self):
        conn = sqlite3.connect(self.db)
        try:
            return dict(conn.execute("SELECT id, npmplus_disable_crowdsec_appsec FROM proxy_host"))
        finally:
            conn.close()

    def run_pass(self, *extra):
        if node_supports_sqlite():
            cmd = [NODE, str(SCRIPT), "--db", str(self.db), "--logs", str(self.logs)]
        else:
            # GitHub runners may ship a node older than 22; the npmplus image's
            # node is current, so the scratch dir mounts in and paths translate.
            cmd = ["docker", "run", "--rm",
                   "-v", f"{self.tmp}:/t",
                   "-v", f"{SCRIPT.parent}:/s:ro",
                   "--entrypoint", "node", DOCKER_IMAGE, "/s/npmplus-host-detection.mjs",
                   "--db", "/t/database.sqlite", "--logs", "/t/logs"]
        result = subprocess.run(
            [*cmd, *extra],
            capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_apply_classifies_observed_hosts_and_leaves_unobserved_ones(self):
        out = self.run_pass("--apply")
        flags = self.flags()
        self.assertEqual(flags[1], 0, "active browser host must lose a stale exemption")
        self.assertEqual(flags[2], 1, "wildcard host's concrete API traffic must exempt it (B5)")
        self.assertEqual(flags[3], 1, "no traffic in window must not reset an operator exemption (B4)")
        self.assertEqual(flags[4], 1, "disabled hosts are never touched")
        self.assertIn("applied 2 host flag updates", out)
        self.assertIn("unchanged (no traffic in window)", out)
        self.assertNotIn("deep.sub.api.test\tapi-only", out, "wildcard must match exactly one label")
        self.assertIn("regenerate", out, "apply must tell the operator about vhost regeneration (B6)")

    def test_report_only_does_not_write(self):
        out = self.run_pass()
        self.assertEqual(self.flags(), {1: 1, 2: 0, 3: 1, 4: 1})
        self.assertIn("mode: report-only", out)

    def test_legacy_schema_degrades_to_report_only(self):
        conn = sqlite3.connect(self.db)
        conn.execute("ALTER TABLE proxy_host DROP COLUMN npmplus_disable_crowdsec_appsec")
        conn.commit()
        conn.close()
        out = self.run_pass("--apply")
        self.assertIn("flag column missing", out)
        self.assertNotIn("host flag updates", out)
        conn = sqlite3.connect(self.db)
        try:
            columns = [r[1] for r in conn.execute("PRAGMA table_info(proxy_host)")]
        finally:
            conn.close()
        self.assertNotIn("npmplus_disable_crowdsec_appsec", columns, "nothing may be written against a dropped column")

    def test_old_lines_outside_window_do_not_count(self):
        old = alog_line("sub.api.test", API_UA, "application/json", when="01/Dec/2020:00:00:00 +0000")
        (self.logs / "access.log").write_text(old + "\n", encoding="utf-8")
        out = self.run_pass("--apply", "--days", "7")
        self.assertEqual(self.flags()[2], 0, "stale traffic must not exempt")
        self.assertIn("unchanged (no traffic in window)", out)


if __name__ == "__main__":
    unittest.main()

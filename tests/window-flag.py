"""Window-scoped appsec restart-flag contract for the CRS control daemon.

The nginx bouncer exempts LAN clients from the fail-closed appsec deny ONLY
while the host daemon reports the restart window (state=running); the flag the
bouncer reads is this file's subject. Contract:
  - every 'running' transition writes the flag fresh (epoch seconds, 0644 so
    the container's uid-1000 process can read it through the ro bind mount);
  - every other transition removes it -- there is no standing exemption;
  - a daemon that restarts onto a stale 'running' clears the flag (the window
    it did not start must not outlive it);
  - a missing control directory is never fatal and writes nothing (no flag =
    no exemption = fail closed).
The module under test ships via the installer heredoc, so this file reads
setup-npmplus.sh as the source of truth (same pattern as bot-mode.py). The
daemon's fcntl import is stubbed off-Linux so the flag contract itself is
testable on any host; the full daemon still needs Linux (bot-mode.py, CI).
"""
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import types
import unittest

try:
    import fcntl  # noqa: F401
except ImportError:  # Windows: the flag contract does not touch flock.
    _stub = types.ModuleType('fcntl')
    _stub.flock = lambda *args, **kwargs: None
    _stub.LOCK_EX = 0
    _stub.LOCK_NB = 0
    sys.modules['fcntl'] = _stub

SOURCE = (Path(__file__).resolve().parents[1] / 'setup-npmplus.sh').read_text()
HELPER = re.search(r"write_root_file /usr/local/lib/npmplus-crs-control\.py 0700 <<'PYTHON'\n(.*?)\nPYTHON", SOURCE, re.S).group(1)


class WindowFlagTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='npmplus-window-flag-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.module = types.ModuleType('window_flag_fixture')
        exec(compile(HELPER, 'crs-control.py', 'exec'), self.module.__dict__)
        m = self.module
        m.STATE = self.root / 'state' / 'state.json'
        m.STATE.parent.mkdir(parents=True)
        self.flag_dir = self.root / 'run' / 'npmplus-crs-control'
        self.flag_dir.mkdir(parents=True)
        m.WINDOW_FLAG = self.flag_dir / 'appsec-window'
        self.control = m.Control()

    def test_running_transition_writes_a_fresh_epoch_flag(self):
        self.control.state = 'running'
        self.control.save()
        self.assertTrue(self.module.WINDOW_FLAG.exists(), 'the running transition did not write the window flag')
        started = int(self.module.WINDOW_FLAG.read_text())
        self.assertLessEqual(abs(started - int(time.time())), 5)

    def test_flag_is_world_readable_so_the_container_can_read_it(self):
        if os.name != "posix":  # NTFS has no chmod; the Linux CI runner enforces this
            self.skipTest("file modes only exist on POSIX")
        self.control.state = 'running'
        self.control.save()
        mode = self.module.WINDOW_FLAG.stat().st_mode & 0o777
        self.assertEqual(mode, 0o644, 'umask must not hide the flag from the container uid')

    def test_every_non_running_transition_removes_the_flag(self):
        for state in ('idle', 'enabled', 'failed', 'rollback-failed'):
            with self.subTest(state=state):
                self.module.WINDOW_FLAG.write_text('1')
                self.control.state = state
                self.control.save()
                self.assertFalse(self.module.WINDOW_FLAG.exists(), f'the {state} transition left the flag behind')

    def test_restarted_daemon_clears_a_stale_running_flag(self):
        self.module.STATE.write_text('{"state": "running", "last_attempt": 1}')
        self.module.WINDOW_FLAG.write_text(str(int(time.time())))
        restarted = self.module.Control()
        self.assertEqual(restarted.state, 'failed')
        self.assertFalse(self.module.WINDOW_FLAG.exists(), 'a window the restarted daemon did not start must not outlive it')

    def test_missing_control_directory_is_not_fatal_and_writes_no_flag(self):
        self.module.WINDOW_FLAG = self.root / 'absent' / 'appsec-window'
        control = self.module.Control()
        control.state = 'running'
        control.save()
        control.state = 'idle'
        control.save()
        self.assertFalse(self.module.WINDOW_FLAG.exists())

    def test_service_unit_allows_writes_to_the_flag_directory(self):
        # ProtectSystem=strict makes every path outside ReadWritePaths
        # read-only for the service. The daemon's flag write is best-effort
        # (missing flag = fail closed), so a missing exemption here is silent:
        # the window runs with the exemption permanently dead and nothing
        # logs it. Proven live on the eval VM (EROFS swallowed, 88 denies,
        # zero exemptions) -- the unit template must name the flag directory.
        unit = re.search(
            r"write_root_file /etc/systemd/system/npmplus-crs-control\.service 0644 <<'EOF'\n(.*?)\nEOF",
            SOURCE, re.S).group(1)
        self.assertIn('ProtectSystem=strict', unit)
        readable = re.search(r'^ReadWritePaths=(.*)$', unit, re.M).group(1).split()
        self.assertIn('/run/npmplus-crs-control', readable,
                      'the sandbox would make the window flag write fail read-only')

    def test_full_cycle_leaves_no_residue_in_the_control_directory(self):
        self.control.state = 'running'
        self.control.save()
        self.control.state = 'idle'
        self.control.save()
        self.assertEqual([entry.name for entry in self.flag_dir.iterdir()], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
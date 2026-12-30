"""CrowdSec log-visibility durability contract.

The agent container runs as uid 0 with all capabilities dropped, so host DAC
governs whether it can tail the nginx logs. History: an ACL-only grant was
silently defeated by start.sh's per-boot normalisation (chmod recomputes the
ACL mask to ---), and a chgrp-only normalisation left fresh-volume logs
root-owned and locked nginx out of its own error.log (CI smoke, 2026-12-27).
This test pins the agreed end state of all five interacting layers so no
future edit can quietly reintroduce either failure.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SETUP = (ROOT / 'setup-npmplus.sh').read_text()
START = (ROOT / 'rootfs' / 'usr' / 'local' / 'bin' / 'start.sh').read_text()


class StartShNormalisation(unittest.TestCase):
    def test_log_dir_normalises_owner_group_and_mode_together(self):
        # owner AND group AND mode must be fixed in one pass; a chgrp-only or
        # chmod-only pass regressed either nginx (root-owned logs) or the
        # agent (mask-squashed ACLs).
        self.assertIn(
            '-not \\( -perm 2750 -a -user "$PUID" -a -gid 0 \\)', START)
        self.assertIn('-exec chown "$PUID:0" {} \\; -exec chmod 2750 {} \\;',
                      START)
        self.assertIn(
            '-not \\( -perm 640 -a -user "$PUID" -a -gid 0 \\)', START)
        self.assertIn('-exec chown "$PUID:0" {} \\; -exec chmod 640 {} \\;',
                      START)

    def test_logs_excluded_from_blanket_chown(self):
        # a blanket chown back to PUID:PGID strips the group-0 grant on
        # every boot; the subtree must be excluded.
        block = re.search(
            r'find /usr/local \\\n\s+/data \\\n\s+/run \\\n\s+/tmp \\\n'
            r'((?:\s+-\S.*\\\n)*?)'
            r'\s+-print0', START)
        self.assertIsNotNone(block, 'blanket chown pass not found')
        self.assertIn("-not -path '/data/nginx/logs*'", block.group(1))

    def test_logs_removed_from_blanket_chmod_lists(self):
        # the 700/600 normalisation must never cover /data/nginx/logs again:
        # chmod 700 on the dir recomputes the ACL mask to ---.
        for m in re.finditer(r'find /data/tls \\\n((?:\s+\S.*\\\n)*?)'
                             r'\s+-type (d|f)', START):
            self.assertNotIn('/data/nginx/logs', m.group(1),
                             'blanket chmod still covers the shared log dir')


class InstallerGrant(unittest.TestCase):
    def test_grant_uses_group_zero_and_acl_together(self):
        fn = re.search(r'grant_crowdsec_log_access\(\) \{\n(.*?)\n\}', SETUP,
                       re.S)
        self.assertIsNotNone(fn, 'grant_crowdsec_log_access missing')
        body = fn.group(1)
        self.assertIn('chgrp -R 0', body)
        self.assertIn('chmod -R g+rX,go-w', body)
        self.assertIn('chmod g+s', body)
        self.assertIn('setfacl -R -m u:0:rx', body)
        self.assertIn('setfacl -d -m u:0:rx', body)

    def test_grant_runs_on_install_restore_and_update(self):
        self.assertEqual(SETUP.count('grant_crowdsec_log_access'), 4,
                         'grant must be defined once and called from the '
                         'install, restore and --update paths')


class HealthcheckProbe(unittest.TestCase):
    def test_probe_reads_bytes_not_metadata(self):
        # uid 0 without DAC_OVERRIDE can report a 0700 dir readable via
        # [ -r ] or pass a glob while open() still returns EACCES (observed
        # live); only a real read attempt is trustworthy.
        var = re.search(r"CROWDSEC_LOG_TEST='([^']+)'", SETUP)
        self.assertIsNotNone(var, 'CROWDSEC_LOG_TEST missing')
        probe = var.group(1)
        self.assertIn('head -c1 /opt/npmplus/nginx/logs/access.log', probe)
        self.assertIn('head -c1 /opt/npmplus/nginx/logs/error.log', probe)
        self.assertIn('cscli lapi status', probe)
        self.assertNotIn('[ -r', probe)
        self.assertNotIn('*.log', probe)

    def test_probe_checks_the_appsec_listener(self):
        # The lua bouncer's fail-closed deny path turns every request into a
        # 403 while the appsec listener (7422) is down. Observed live: a bot-mode
        # switch restarts crowdsec and the admin's own dashboard requests are
        # denied for ~18s because the healthcheck passed at LAPI-up, ~33s before
        # appsec was listening. The probe must gate on 7422 so "healthy" means
        # "the bouncer can actually reach appsec".
        var = re.search(r"CROWDSEC_LOG_TEST='([^']+)'", SETUP)
        self.assertIsNotNone(var, 'CROWDSEC_LOG_TEST missing')
        probe = var.group(1)
        self.assertIn('nc -z 127.0.0.1 7422', probe,
                      'healthcheck must probe the appsec listener, not just LAPI')

    def test_all_three_compose_paths_emit_the_probe(self):
        # fresh-install generator, aux-hardening merge, --update rewrite.
        self.assertGreaterEqual(SETUP.count('CMD-SHELL'), 3)

    def test_update_rewrites_the_legacy_healthcheck(self):
        # the --update self-heal greps for the old lapi-only line (either
        # compose quoting style) and replaces it; compare with regex
        # metacharacters (backslashes, optional-quote ?) stripped.
        stripped = SETUP.replace('\\', '').replace('?', '')
        self.assertIn('"CMD", "cscli", "lapi", "status"', stripped)
        self.assertIn('upgrading the crowdsec healthcheck', SETUP)


class Doctor(unittest.TestCase):
    def test_doctor_has_the_readability_check(self):
        self.assertIn('2c. can the crowdsec agent read the nginx logs', SETUP)


if __name__ == '__main__':
    unittest.main(verbosity=2)

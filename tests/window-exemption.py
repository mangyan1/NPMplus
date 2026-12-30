"""Run inside the NPMplus image: real nginx/bouncer, dead appsec = restart window.

docker run --rm --network none --entrypoint python3 -v REPO:/repo:ro IMAGE /repo/tests/window-exemption.py
No published ports, production data, or external traffic.

Proves the owner-approved window-scoped LAN exemption end to end:
  - appsec unreachable + NO flag      -> fail-closed 403 (LAN and WAN alike)
  - appsec unreachable + FRESH flag   -> LAN 200, WAN 403 (incl. range edges)
  - appsec unreachable + STALE flag   -> 403 (the TTL safety net for a
    daemon that crashed without clearing)
  - fresh flag + LAPI ban decision    -> 403 (the decision layer is untouched)
  - appsec ALIVE + fresh flag         -> WAF verdicts still served (deny 403,
    clean 200): the exemption exists only on the failure branch
Also proves the bouncer patch is fail-loud on anchor drift. The window module
and the patch script come from the repo mount, so this harness runs against
any image build of the pinned bouncer.
"""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FLAG = Path("/run/npmplus-crs-control/appsec-window")
WINDOW_MODULE = Path("/usr/local/share/lua/5.1/npmplus_window.lua")
BOUNCER = Path("/usr/local/share/lua/5.1/crowdsec.lua")
CACHE_TTL = 2.0  # npmplus_window.lua's per-worker cache; tests sleep past it
DEAD_APPSEC = "http://127.0.0.1:18092/"  # nothing listens: connection refused
LIVE_APPSEC = "http://127.0.0.1:18091/"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.server.server_port == 18090:  # fake LAPI: one banned visitor
            # live mode queries /v1/decisions?ip=<ip> per request; the bouncer
            # treats the literal body "null" as "no decision" and indexes
            # [1] of anything else, so every non-banned IP must answer null.
            if "2001:db8::1234" in self.path:
                body = json.dumps([{"value": "2001:db8::1234", "scope": "Ip", "type": "ban",
                                    "origin": "crowdsec", "scenario": "fixture"}]).encode()
            else:
                body = b"null"
            status = 200
        elif self.server.server_port == 18091:  # fake appsec, consulted from phase 5 on
            # the bouncer always requests the APPSEC_URL base; the client's URI
            # arrives in the x-crowdsec-appsec-uri header, so branch on that.
            uri = self.headers.get("x-crowdsec-appsec-uri", "")
            status = 403 if uri == "/deny" else 200
            result = {"action": "ban"} if status == 403 else {}
            body = json.dumps(result).encode()
        else:
            status, body = 200, b"{}"
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class WindowExemptionTests(unittest.TestCase):
    def setUp(self):
        shutil.copyfile(ROOT / "rootfs/usr/local/share/lua/5.1/npmplus_window.lua", WINDOW_MODULE)
        script = str(ROOT / "rootfs/usr/local/bin/instrument-crowdsec-window.py")
        original = BOUNCER.read_text()
        # The drift guard must reject a bouncer whose failure anchor moved.
        drifted = original.replace("Fallback because of err", "Fallback because of ERROR")
        self.assertNotEqual(drifted, original, "the pinned bouncer no longer carries the anchor at all")
        BOUNCER.write_text(drifted)
        try:
            rejected = subprocess.run([sys.executable, script], capture_output=True)
        finally:
            BOUNCER.write_text(original)
        self.assertNotEqual(rejected.returncode, 0, "the patch accepted a drifted bouncer")
        marker = 'require("npmplus_window").exempt(ip)'
        if marker not in BOUNCER.read_text():
            subprocess.run(["python3", script], check=True)
        self.assertIn(marker, BOUNCER.read_text())
        self.services = []
        for port in (18089, 18090, 18091):  # 18092 stays dead on purpose
            service = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            threading.Thread(target=service.serve_forever, daemon=True).start()
            self.addCleanup(service.server_close)
            self.addCleanup(service.shutdown)
            self.services.append(service)
        self.temp = tempfile.TemporaryDirectory(prefix="npmplus-window-")
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.clear_flag)
        directory = Path(self.temp.name)
        self.directory = directory
        (directory / "logs").mkdir()
        config = (ROOT / "rootfs/etc/crowdsec.conf.original").read_text()
        config = config.replace("${CROWDSEC_LAPI_URL}", "http://127.0.0.1:18090").replace("${API_KEY}", "fixture-key")
        config = config.replace("APPSEC_URL=\n", f"APPSEC_URL={DEAD_APPSEC}\n")
        config = config.replace("APPSEC_FAILURE_ACTION=passthrough", "APPSEC_FAILURE_ACTION=deny")
        config = config.replace("/var/lib/crowdsec/lua/templates/ban.html", "/etc/ban.html.original")
        config = config.replace("/var/lib/crowdsec/lua/templates/captcha.html", "/etc/captcha.html.original")
        self.bouncer_conf = directory / "bouncer.conf"
        self.bouncer_conf.write_text(config)
        self.conf = directory / "nginx.conf"
        self.conf.write_text(f'''
worker_processes 1;
pid {directory}/nginx.pid;
error_log {directory}/error.log info;
events {{ worker_connections 64; }}
http {{
 lua_shared_dict crowdsec_cache 10m;
 init_by_lua_block {{ cs = require "crowdsec"; assert(cs.init("{directory}/bouncer.conf", "fixture/v1")) }}
 server {{
  listen 127.0.0.1:18088;
  set_real_ip_from 127.0.0.1;
  real_ip_header X-Fixture-IP;
  location / {{ access_by_lua_block {{ cs.Allow(ngx.var.remote_addr) }} proxy_pass http://127.0.0.1:18089; }}
 }}
}}
''')
        self.process = subprocess.Popen(
            ["nginx", "-p", self.temp.name, "-c", str(self.conf), "-g", "daemon off;"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def tearDown(self):
        self.process.terminate()
        self.process.wait(timeout=10)
        self.process.stdout.close()
        self.process.stderr.close()
        if self.process.returncode not in (0, -15):
            print((self.directory / "error.log").read_text())
        log = (self.directory / "error.log").read_text()
        # The exemption must announce itself, and the unexempted denies must too.
        self.assertIn("restart-window exemption", log)
        self.assertIn("denied '8.8.8.8' with 'ban'", log)

    @staticmethod
    def write_flag(age=0):
        FLAG.parent.mkdir(parents=True, exist_ok=True)
        FLAG.write_text(str(int(time.time()) - age))
        FLAG.chmod(0o644)
        FLAG.parent.chmod(0o755)

    @staticmethod
    def clear_flag():
        try:
            FLAG.unlink()
        except FileNotFoundError:
            pass

    def request(self, route="/", client_ip=None):
        connection = http.client.HTTPConnection("127.0.0.1", 18088, timeout=5)
        headers = {"X-Fixture-IP": client_ip} if client_ip else {}
        connection.request("GET", route, headers=headers)
        status = connection.getresponse().status
        connection.close()
        return status

    def settle(self):
        time.sleep(CACHE_TTL + 0.2)

    def test_window_scoped_lan_exemption(self):
        # Phase 1: appsec down, NO flag -> the fail-closed deny stands for everyone.
        self.clear_flag()
        self.settle()
        self.assertEqual(self.request(), 403, "no-flag LAN request was not denied")
        self.assertEqual(self.request(client_ip="8.8.8.8"), 403)

        # Phase 2: fresh flag -> LAN passes, everyone else stays denied.
        self.write_flag()
        self.settle()
        for client in (None, "10.1.2.3", "172.16.5.4", "192.168.1.77", "::1"):
            self.assertEqual(self.request(client_ip=client), 200, f"LAN client {client} was not exempted")
        for client in ("8.8.8.8", "172.15.0.1", "172.32.0.1", "192.167.255.255",
                       "169.254.10.1", "100.64.1.1", "2001:db8::99"):
            self.assertEqual(self.request(client_ip=client), 403, f"WAN client {client} was exempted")

        # Phase 3: stale flag (daemon crashed 200s ago) -> the TTL net denies.
        self.write_flag(age=200)
        self.settle()
        self.assertEqual(self.request(), 403, "a stale window flag still exempted")

        # Phase 4: fresh flag + a stored ban -> the decision layer still bites.
        self.write_flag()
        self.settle()
        self.assertEqual(self.request(client_ip="2001:db8::1234"), 403, "a banned IP passed during the window")

        # Phase 5: appsec ALIVE + fresh flag -> WAF verdicts are never exempted.
        # Readiness: only the reloaded workers answer /deny with the WAF's 403;
        # stale workers still on the dead-appsec conf would exempt it to 200.
        self.bouncer_conf.write_text(
            self.bouncer_conf.read_text().replace(DEAD_APPSEC, LIVE_APPSEC))
        subprocess.run(["nginx", "-p", self.temp.name, "-c", str(self.conf), "-s", "reload"], check=True)
        for _ in range(50):
            try:
                if self.request("/deny") == 403:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            self.fail("nginx did not reload onto the live appsec")
        self.write_flag()
        self.settle()
        self.assertEqual(self.request(), 200, "clean request failed while appsec was alive")
        self.assertEqual(self.request("/deny"), 403, "a WAF ban was exempted during the window")


if __name__ == "__main__":
    unittest.main(verbosity=2)
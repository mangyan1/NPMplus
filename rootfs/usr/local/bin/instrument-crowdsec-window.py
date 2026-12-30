"""Post-build patch for the pinned lua-cs-bouncer, fail-loud on drift.

One insertion on the appsec-UNREACHABLE branch of AppSecCheck (owner-approved
Option C, 2026-12-30): while the host control daemon reports the bot-mode
restart window, LAN clients are allowed instead of fail-closed denied. The
exemption is window-scoped by the daemon's flag (npmplus_window.lua: written
only on 'running' transitions, expired by age) and by this branch's position:
a healthy appsec, an unreadable body, a stored decision, or any non-LAN
client all keep the fail-closed / decision behavior untouched. The branch
also covers the large-body connection-close case; overlapping that with a
live window exempts a LAN client uninspected (accepted: operator-initiated,
LAN only), and outside a window the deny stands exactly as before.
"""
from pathlib import Path

filename = Path("/usr/local/share/lua/5.1/crowdsec.lua")
source = filename.read_text()
anchor = ('    ngx.log(ngx.ERR, "Fallback because of err: " .. err .. " (body: " .. body_len .. " bytes)")\n'
          '    return ok, remediation, status_code, {}, err')
if source.count(anchor) != 1:
    raise SystemExit("CrowdSec appsec-failure anchor changed; review the window exemption before upgrading")
patched = ('    ngx.log(ngx.ERR, "Fallback because of err: " .. err .. " (body: " .. body_len .. " bytes)")\n'
           '    if require("npmplus_window").exempt(ip) then\n'
           '      ngx.log(ngx.WARN, "[Crowdsec] appsec unreachable; restart-window exemption for LAN client " .. ip)\n'
           '      return true, "allow", 200, {}, nil\n'
           '    end\n'
           '    return ok, remediation, status_code, {}, err')
filename.write_text(source.replace(anchor, patched))
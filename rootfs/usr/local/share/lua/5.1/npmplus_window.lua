--- Window-scoped LAN exemption for the appsec-unreachable fail-closed path.
---
--- Owner-approved design (2026-12-30): while the host CRS control daemon
--- reports the bot-mode restart window (state=running) it writes
--- /run/npmplus-crs-control/appsec-window (epoch seconds) into the directory
--- bind-mounted read-only into this container, and removes it on every other
--- transition. The bouncer consults this module ONLY from the appsec-failure
--- branch of AppSecCheck. With no flag -- or a flag older than WINDOW_MAX
--- seconds, the safety net for a daemon that crashed without clearing --
--- there is no exemption and the fail-closed deny stands.
---
--- The exemption key is the caller-supplied IP ($remote_addr after the realip
--- module resolved the trusted proxies), never a client header: this module
--- reads no request variables at all. LAN means RFC1918 + loopback for IPv4
--- and ::1 for IPv6; IPv6 ULA/link-local are deliberately NOT exempted
--- (128-bit banding is bug-prone, and the admin path is IPv4 on the
--- supported topologies).
local _M = {}

local FLAG_PATH = "/run/npmplus-crs-control/appsec-window"
local WINDOW_MAX = 150 -- seconds; live windows measured ~74s, the UI estimate is 90s
local CACHE_TTL = 2 -- per-worker seconds; keeps the failure path cheap
local CLOCK_SKEW = 5 -- seconds of tolerance for a flag written moments ago

local cache = { at = 0, active = false }

-- Pure IPv4 dotted-quad -> integer; nil for anything else.
local function ipv4_number(ip)
  if type(ip) ~= "string" then
    return nil
  end
  local a, b, c, d = ip:match("^(%d+)%.(%d+)%.(%d+)%.(%d+)$")
  if not a then
    return nil
  end
  a, b, c, d = tonumber(a), tonumber(b), tonumber(c), tonumber(d)
  if a > 255 or b > 255 or c > 255 or d > 255 then
    return nil
  end
  return ((a * 256 + b) * 256 + c) * 256 + d
end

-- The four LAN v4 ranges, compared by integer shift (exact: 2^32 fits a double).
local LAN_V4 = {
  { base = 10 * 2 ^ 24, bits = 8 },                 -- 10.0.0.0/8
  { base = (172 * 256 + 16) * 2 ^ 16, bits = 12 },  -- 172.16.0.0/12
  { base = (192 * 256 + 168) * 2 ^ 16, bits = 16 }, -- 192.168.0.0/16
  { base = 127 * 2 ^ 24, bits = 8 },                -- 127.0.0.0/8
}

function _M.is_lan(ip)
  if ip == "::1" then
    return true
  end
  local n = ipv4_number(ip)
  if n == nil then
    return false
  end
  for _, range in ipairs(LAN_V4) do
    local shift = 2 ^ (32 - range.bits)
    if math.floor(n / shift) == math.floor(range.base / shift) then
      return true
    end
  end
  return false
end

--- Pure freshness check: flag content (epoch seconds) against now.
function _M.window_fresh(now, content)
  local started = tonumber((content or ""):match("%d+"))
  if started == nil then
    return false
  end
  local age = now - started
  return age >= -CLOCK_SKEW and age <= WINDOW_MAX
end

function _M.window_active()
  local now = ngx.now()
  if now - cache.at < CACHE_TTL then
    return cache.active
  end
  local active = false
  local file = io.open(FLAG_PATH, "r")
  if file then
    local content = file:read("*a")
    file:close()
    active = _M.window_fresh(now, content)
  end
  cache.at = now
  cache.active = active
  return active
end

function _M.exempt(ip)
  return _M.window_active() and _M.is_lan(ip)
end

return _M
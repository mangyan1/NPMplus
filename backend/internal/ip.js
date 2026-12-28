import { isIP } from "node:net";

// Generic IPv4/IPv6 normalizer shared by the CrowdSec attacker/history code.
// Returns null for anything that is not a valid IPv4 or IPv6 literal.
const IPV4V6_CHARS = /^[0-9a-fA-F.:]+$/u;
const canonicalIp = (value) => {
	if (typeof value !== "string" || value.length > 45 || !IPV4V6_CHARS.test(value)) return null;
	if (isIP(value) === 6) return new URL(`http://[${value}]`).hostname.slice(1, -1);
	return isIP(value) === 4 ? value : null;
};

export { canonicalIp };

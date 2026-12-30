// Regression tests for mangyan1/NPMplus#163: proxy hosts with a host-level
// auth_request provider rendered zone "<name> k;" (empty size) when the caller
// did not expand the locations relation (the REGENERATE_ALL path in setup.js).
// The generation must now fail loudly instead of emitting an invalid nginx config.
import "./helpers/environment.js";
import assert from "node:assert/strict";
import os from "node:os";
import it from "node:test";
import internalNginx from "../internal/nginx.js";

const envVarPattern = /AUTH_REQUEST_TINYAUTH_UPSTREAM/u;
const guardPattern = /auth-request provider/u;

const fixture = (overrides = {}) => ({
	id: 91,
	created_on: "2026-01-01 00:00:00",
	modified_on: "2026-01-01 00:00:00",
	owner_user_id: 1,
	enabled: 1,
	is_deleted: 0,
	name: "qa-auth-request",
	meta: {},
	domain_names: ["qa.example.test"],
	certificate_id: 1,
	ssl_forced: 0,
	npmplus_auth_request: "tinyauth",
	npmplus_auth_request_upstream: "",
	npmplus_access_list_type: "public",
	...overrides,
});

const withoutEnv = async (name, fn) => {
	const saved = process.env[name];
	delete process.env[name];
	try {
		return await fn();
	} finally {
		if (saved !== undefined) process.env[name] = saved;
	}
};

it("fails loudly for a host-level auth_request host with no locations and no upstream (issue #163)", async () => {
	await withoutEnv("AUTH_REQUEST_TINYAUTH_UPSTREAM", async () => {
		await assert.rejects(internalNginx.generateConfig("proxy_host", fixture()), (err) => {
			assert.match(String(err.message), envVarPattern);
			return true;
		});
	});
});

it("fails loudly when locations is an empty array and no upstream resolves (issue #163)", async () => {
	await withoutEnv("AUTH_REQUEST_TINYAUTH_UPSTREAM", async () => {
		await assert.rejects(internalNginx.generateConfig("proxy_host", fixture({ locations: [] })), (err) => {
			assert.match(String(err.message), envVarPattern);
			return true;
		});
	});
});

it("hosts without auth_request are not affected by the guard (reaches rendering)", async () => {
	const err = await internalNginx
		.generateConfig("proxy_host", fixture({ npmplus_auth_request: "none", locations: [] }))
		.catch((e) => e);
	// rendering itself may fail on platforms without /data or /proc, but it must
	// never fail with the auth-request guard on a host that selects no provider
	assert.doesNotMatch(String(err?.message ?? ""), envVarPattern);
});

it("computes the auth-request zone size without the locations relation (issue #163)", {
	skip: os.name !== "posix",
}, async () => {
	const saved = process.env.AUTH_REQUEST_TINYAUTH_UPSTREAM;
	process.env.AUTH_REQUEST_TINYAUTH_UPSTREAM = "http:/...923";
	try {
		// no forward_scheme/upstream rendering needed; the tinyauth zone must be
		// derived purely from the env fallback even with locations undefined
		const host = fixture({ locations: undefined });
		// reach the context without touching the filesystem: the call may still
		// fail later at writeFile on CI runners, but never with the guard error
		const err = await internalNginx.generateConfig("proxy_host", host).catch((e) => e);
		assert.doesNotMatch(String(err?.message ?? ""), guardPattern);
	} finally {
		if (saved === undefined) delete process.env.AUTH_REQUEST_TINYAUTH_UPSTREAM;
		else process.env.AUTH_REQUEST_TINYAUTH_UPSTREAM = saved;
	}
});

// Upstream 39024526 generalised the "-send-basic-auth" suffix from an
// authentik-only special case to every provider. The issue #163 guard has to
// follow it: a host selecting tinyauth-send-basic-auth with no resolvable
// upstream would otherwise render `zone auth_request_tinyauth_<id> k;` with an
// empty size and break nginx -t for the whole instance.
it("fails loudly for tinyauth-send-basic-auth with no upstream (generalised guard)", async () => {
	await withoutEnv("AUTH_REQUEST_TINYAUTH_UPSTREAM", async () => {
		await assert.rejects(
			internalNginx.generateConfig("proxy_host", fixture({ npmplus_auth_request: "tinyauth-send-basic-auth" })),
			(err) => {
				assert.match(String(err.message), envVarPattern);
				return true;
			},
		);
	});
});

// A location-bearing host also computes the FORWARD upstream zone size, which
// reads /proc/self/smaps; POSIX-only for that reason (same as the test below).
it("fails loudly for a location-level tinyauth-send-basic-auth with no upstream", {
	skip: os.name !== "posix",
}, async () => {
	await withoutEnv("AUTH_REQUEST_TINYAUTH_UPSTREAM", async () => {
		await assert.rejects(
			internalNginx.generateConfig(
				"proxy_host",
				fixture({
					npmplus_auth_request: "none",
					locations: [
						{
							id: 911,
							created_on: "2026-01-01 00:00:00",
							modified_on: "2026-01-01 00:00:00",
							enabled: true,
							path: "/send-basic-auth",
							forward_scheme: "http",
							forward_host: "127.0.0.1",
							forward_port: 8080,
							npmplus_auth_request: "tinyauth-send-basic-auth",
							npmplus_auth_request_upstream: "",
							access_lists: [],
						},
					],
				}),
			),
			(err) => {
				assert.match(String(err.message), envVarPattern);
				return true;
			},
		);
	});
});

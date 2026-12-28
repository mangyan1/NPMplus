// Regression coverage for the Anubis retirement migration: BOTH tables that
// carried the removed 'anubis' auth-request enum must be reset. The location
// table was missed in the first cut (final-review finding 2) - a stale
// location-level 'anubis' fails schema validation on the next host edit and
// the UI no longer offers the value. Locations reset to 'global' (inherit the
// host's post-migration choice), never 'none': an explicit 'none' at location
// level would silently disable auth on locations of hosts that use a real
// provider.
import "./helpers/environment.js";
import assert from "node:assert/strict";
import it from "node:test";
import knexFactory from "knex";
import { up } from "../migrations/20261228000000_drop_anubis.js";

it("drop_anubis resets host AND location auth_request rows", async () => {
	const db = knexFactory({
		client: "better-sqlite3",
		connection: { filename: ":memory:" },
		useNullAsDefault: true,
	});
	try {
		await db.schema.createTable("proxy_host", (table) => {
			table.increments();
			table.string("npmplus_auth_request").notNullable().defaultTo("none");
			table.string("npmplus_auth_request_upstream").notNullable().defaultTo("");
		});
		await db.schema.createTable("npmplus_location", (table) => {
			table.increments();
			table.integer("proxy_host_id").notNullable();
			table.string("npmplus_auth_request").notNullable().defaultTo("global");
			table.string("npmplus_auth_request_upstream").notNullable().defaultTo("");
		});
		await db("proxy_host").insert([
			{
				id: 1,
				npmplus_auth_request: "anubis",
				npmplus_auth_request_upstream: "http://anubis:8080",
			},
			{
				id: 2,
				npmplus_auth_request: "tinyauth",
				npmplus_auth_request_upstream: "http://tinyauth:8923",
			},
		]);
		await db("npmplus_location").insert([
			{
				id: 1,
				proxy_host_id: 1,
				npmplus_auth_request: "anubis",
				npmplus_auth_request_upstream: "http://anubis:8080",
			},
			{
				id: 2,
				proxy_host_id: 2,
				npmplus_auth_request: "tinyauth",
				npmplus_auth_request_upstream: "http://tinyauth:8923",
			},
			{
				id: 3,
				proxy_host_id: 2,
				npmplus_auth_request: "global",
				npmplus_auth_request_upstream: "",
			},
		]);

		await up(db);

		const hosts = await db("proxy_host")
			.select("id", "npmplus_auth_request", "npmplus_auth_request_upstream")
			.orderBy("id");
		assert.deepEqual(hosts[0], {
			id: 1,
			npmplus_auth_request: "none",
			npmplus_auth_request_upstream: "",
		});
		assert.equal(hosts[1].npmplus_auth_request, "tinyauth");
		const locations = await db("npmplus_location")
			.select("id", "npmplus_auth_request", "npmplus_auth_request_upstream")
			.orderBy("id");
		assert.deepEqual(locations[0], {
			id: 1,
			npmplus_auth_request: "global",
			npmplus_auth_request_upstream: "",
		});
		assert.equal(locations[1].npmplus_auth_request, "tinyauth");
		assert.equal(locations[2].npmplus_auth_request, "global");
	} finally {
		await db.destroy();
	}
});

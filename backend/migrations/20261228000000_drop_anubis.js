import { migrate as logger } from "../logger.js";

const migrateName = "drop_anubis";

/**
 * Migrate
 *
 * @see https://knexjs.org/guide/migrations.html#migration-api
 *
 * @param   {Object} knex
 * @returns {Promise}
 */
const up = async (knex) => {
	logger.info(`[${migrateName}] Migrating Up...`);

	// Reset proxy hosts still configured for the removed Anubis auth provider;
	// the CrowdSec bot challenge is the sole bot-defense layer now.
	await knex("proxy_host")
		.where("npmplus_auth_request", "anubis")
		.update({ npmplus_auth_request: "none", npmplus_auth_request_upstream: "" });

	// Locations carried the same removed enum value; reset them to 'global'
	// (inherit the host) rather than 'none' - an explicit location-level 'none'
	// would silently disable auth on locations of hosts that still use a real
	// provider.
	await knex("npmplus_location")
		.where("npmplus_auth_request", "anubis")
		.update({ npmplus_auth_request: "global", npmplus_auth_request_upstream: "" });

	// Drop the dead Anubis reporting tables.
	await knex.schema.dropTableIfExists("anubis_event");
	await knex.schema.dropTableIfExists("anubis_sample");

	logger.info(`[${migrateName}] proxy_host + location reset + anubis tables dropped`);
};

/**
 * Undo Migrate
 *
 * @param   {Object} _knex
 * @returns {Promise}
 */
const down = (_knex) => {
	throw new Error(`[${migrateName}] You can't migrate down this one.`);
};

export { down, up };

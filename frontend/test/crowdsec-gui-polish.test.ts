// biome-ignore lint/correctness/noNodejsModules: this file is executed by Node's test runner.
import assert from "node:assert/strict";
// biome-ignore lint/correctness/noNodejsModules: this file is executed by Node's test runner.
import it from "node:test";
import type { BotModeStatus } from "../src/api/backend/getCrowdsecBotMode.ts";
import { applyPhase, helpIdFor, modeBadgeClass } from "../src/pages/Crowdsec/botMode.ts";
import { filterMasked, REDACTED, splitRedacted } from "../src/pages/Crowdsec/maskedLogs.ts";

const status = (over: Partial<BotModeStatus> = {}): BotModeStatus => ({
	available: true,
	eligible: true,
	mode: "balanced",
	installed: { balanced: true, strict: false, permissive: false },
	state: "running",
	retryAfter: 0,
	...over,
});

it("mode badges carry the tone the operator reads as posture", () => {
	assert.equal(modeBadgeClass("balanced"), "bg-green-lt");
	assert.equal(modeBadgeClass("strict"), "bg-red-lt");
	assert.equal(modeBadgeClass("permissive"), "bg-blue-lt");
	assert.equal(modeBadgeClass(null), "bg-secondary-lt");
});

it("help text exists for every mode and for the unknown-mode case", () => {
	for (const mode of ["balanced", "strict", "permissive"] as const)
		assert.equal(helpIdFor(mode), `crowdsec.botmode.help.${mode}`);
	assert.equal(helpIdFor(null), "crowdsec.botmode.help.unknown");
});

it("the apply lifecycle is derived from the daemon state, never from the click", () => {
	assert.equal(applyPhase(status(), null), "ready");
	// requested strict, daemon still reports balanced and is working
	assert.equal(applyPhase(status({ state: "idle" }), "strict"), "applying");
	assert.equal(applyPhase(status({ mode: "strict", state: "running" }), "strict"), "applied");
	assert.equal(applyPhase(status({ mode: "balanced", state: "failed" }), "strict"), "failed");
	assert.equal(applyPhase(status({ mode: "balanced", state: "rollback-failed" }), "strict"), "rollback-failed");
	// fail-closed panels: no mode guessing on old daemons or unmanaged hosts
	assert.equal(applyPhase(status({ eligible: false }), null), "ineligible");
	assert.equal(applyPhase(status({ mode: null }), null), "unknown");
});

it("an undefined query result is still loading, not failed", () => {
	assert.equal(applyPhase(undefined, null), "loading");
});

it("redacted spans are split without ever rejoining into a raw value", () => {
	assert.deepEqual(splitRedacted(`plain line ban=${REDACTED} done`), [
		{ text: "plain line ban=", redacted: false },
		{ text: REDACTED, redacted: true },
		{ text: " done", redacted: false },
	]);
	// markers at both edges and back-to-back markers keep every non-marker text
	assert.deepEqual(splitRedacted(`${REDACTED}x${REDACTED}${REDACTED}`), [
		{ text: REDACTED, redacted: true },
		{ text: "x", redacted: false },
		{ text: REDACTED, redacted: true },
		{ text: REDACTED, redacted: true },
	]);
	assert.deepEqual(splitRedacted("no secrets here"), [{ text: "no secrets here", redacted: false }]);
	// a near-miss marker is plain text: the renderer never decorates what the
	// host did not actually mask
	assert.deepEqual(splitRedacted("fake [REDACTED out"), [{ text: "fake [REDACTED out", redacted: false }]);
});

it("the client-side filter only ever runs over already-masked lines", () => {
	const lines = [`ban ${REDACTED} ok`, "unrelated line", `${REDACTED} first`];
	assert.deepEqual(filterMasked(lines, ""), lines);
	assert.deepEqual(filterMasked(lines, "BAN"), [lines[0]]);
	assert.deepEqual(filterMasked(lines, "first"), [lines[2]]);
	assert.deepEqual(filterMasked(lines, "nothing matches"), []);
});

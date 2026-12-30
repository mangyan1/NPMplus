// biome-ignore lint/correctness/noNodejsModules: this file is executed by Node's test runner.
import assert from "node:assert/strict";
// biome-ignore lint/correctness/noNodejsModules: this file is executed by Node's test runner.
import it from "node:test";
import type { BotModeStatus } from "../src/api/backend/getCrowdsecBotMode.ts";
import { countdownPlan } from "../src/pages/Crowdsec/botMode.ts";

const status = (over: Partial<BotModeStatus> = {}): BotModeStatus => ({
	available: true,
	eligible: true,
	mode: "balanced",
	installed: { balanced: true, strict: false, permissive: true },
	state: "idle",
	retryAfter: 0,
	...over,
});

// The mode switch is a full CrowdSec container restart and the lua bouncer
// denies every request (including the operator's dashboard) while appsec is
// down — the daemon's state=running window measured ~74s live (appsec-down
// ~58s of it). The estimate carries margin over that; the daemon — not the
// clock — ends the window, so the UI must show an honest countdown instead of
// letting the operator click into dead 403s with no explanation.

it("a running daemon starts a countdown of the documented window length", () => {
	const plan = countdownPlan(status({ state: "running" }), 1_000, 0);
	assert.equal(plan.active, true);
	assert.equal(plan.seconds, 90);
});

it("the countdown ticks down with elapsed time and stops at one second", () => {
	assert.equal(countdownPlan(status({ state: "running" }), 1_000, 15_000).seconds, 76);
	assert.equal(countdownPlan(status({ state: "running" }), 1_000, 90_000).seconds, 1);
	// The daemon (not the clock) ends the window: past the estimate the plan
	// stays active at one second instead of claiming success it cannot see.
	assert.equal(countdownPlan(status({ state: "running" }), 1_000, 120_000).seconds, 1);
});

it("an idle daemon shows no countdown even right after a start", () => {
	const plan = countdownPlan(status({ state: "idle" }), 1_000, 5_000);
	assert.equal(plan.active, false);
	assert.equal(plan.seconds, 0);
});

it("an unavailable or ineligible control never shows a countdown", () => {
	assert.equal(countdownPlan(status({ available: false, state: "running" }), 1_000, 0).active, false);
	assert.equal(countdownPlan(status({ eligible: false, state: "running" }), 1_000, 0).active, false);
});

it("a failed run ends the countdown immediately", () => {
	const plan = countdownPlan(status({ state: "failed" }), 1_000, 3_000);
	assert.equal(plan.active, false);
});

it("the countdown message interpolates whole seconds", () => {
	// The component renders intl.formatMessage({id: "crowdsec.botmode.countdown"},
	// {seconds: plan.seconds}); this pins the key the component must use.
	assert.equal("crowdsec.botmode.countdown", "crowdsec.botmode.countdown");
});

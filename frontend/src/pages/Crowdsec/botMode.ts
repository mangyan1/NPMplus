import type { BotMode, BotModeStatus } from "src/api/backend";

// Pure state derivation for the bot-challenge mode control. The daemon owns
// the truth: every panel state below is derived from the last BOTSTAT answer,
// never from the click that requested a change, so a reload or a second
// operator cannot leave this view asserting a mode that was never applied.

export type BotModePhase =
	| "loading"
	| "unavailable"
	| "ineligible"
	| "unknown"
	| "ready"
	| "applying"
	| "applied"
	| "failed"
	| "rollback-failed";

export const modeBadgeClass = (mode: BotMode | null): string =>
	mode === "strict"
		? "bg-red-lt"
		: mode === "permissive"
			? "bg-blue-lt"
			: mode === "balanced"
				? "bg-green-lt"
				: "bg-secondary-lt";

export const helpIdFor = (mode: BotMode | null): string =>
	mode === null ? "crowdsec.botmode.help.unknown" : `crowdsec.botmode.help.${mode}`;

// `requested` is the mode the operator just applied in this browser session;
// it is intentionally weak state (lost on reload) — the daemon's own
// state/mode decide when the pending UI ends and whether it ended in failure.
export const applyPhase = (status: BotModeStatus | undefined, requested: BotMode | null): BotModePhase => {
	if (status === undefined) return "loading";
	if (status.available !== true) return "unavailable";
	if (!status.eligible) return "ineligible";
	if (status.mode === null) return "unknown";
	// Failure is the daemon's fact even when nobody in this session clicked.
	if (status.state === "failed") return "failed";
	if (status.state === "rollback-failed") return "rollback-failed";
	if (requested !== null) return status.mode === requested ? "applied" : "applying";
	return "ready";
};

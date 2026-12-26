import * as api from "./base";

export const BOT_MODES = ["balanced", "strict", "permissive"] as const;
export type BotMode = (typeof BOT_MODES)[number];
export type BotModeState = "idle" | "running" | "failed" | "rollback-failed";

// Wire shape after the api layer's camelCase conversion. An old daemon that
// does not speak BOTSTAT makes the backend answer 503; the route never
// invents a mode, and neither may this client.
export interface BotModeStatus {
	available: boolean;
	eligible: boolean;
	mode: BotMode | null;
	installed: Record<BotMode, boolean>;
	state: BotModeState;
	retryAfter: number;
}

export interface BotModeAck {
	accepted: true;
	state: "idle" | "running";
}

export async function getCrowdsecBotMode(signal?: AbortSignal): Promise<BotModeStatus> {
	return await api.get({ url: "/crowdsec/bot-mode" }, signal);
}

export async function setCrowdsecBotMode(mode: BotMode): Promise<BotModeAck> {
	return await api.post({ url: "/crowdsec/bot-mode", data: { mode } });
}

import * as api from "./base";

// The closed source parameter: exactly the three values the host daemon
// answers for. Anything else never leaves this client.
export const LOG_SOURCES = ["agent", "lapi", "bouncer"] as const;
export type LogSource = (typeof LOG_SOURCES)[number];

export interface CrowdsecLogsResult {
	available: boolean;
	source: LogSource;
	lines: string[];
	truncated: boolean;
	count: number;
}

// Lazy by contract: this is only ever called from an explicit user action.
// Nothing on the dashboard fetches logs at mount or on an interval.
export async function getCrowdsecLogs(source: LogSource, signal?: AbortSignal): Promise<CrowdsecLogsResult> {
	return await api.get({ url: "/crowdsec/logs", params: { source } }, signal);
}

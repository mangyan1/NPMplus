// Pure helpers for the lazy System-logs panel. Lines arrive from the API
// already masked by the host (and re-masked by the web app); this module only
// splits the marker into render segments and filters already-masked text.
// Nothing here may join segments back into an HTML string — segments render as
// separate nodes so a line can never smuggle markup into the panel.

export const REDACTED = "[REDACTED]";

export interface LogSegment {
	text: string;
	redacted: boolean;
}

export const splitRedacted = (line: string): LogSegment[] => {
	const parts = line.split(REDACTED);
	const segments: LogSegment[] = [];
	parts.forEach((part, index) => {
		if (index > 0) segments.push({ text: REDACTED, redacted: true });
		if (part !== "") segments.push({ text: part, redacted: false });
	});
	return segments.length > 0 ? segments : [{ text: "", redacted: false }];
};

export const filterMasked = (lines: string[], query: string): string[] => {
	const q = query.trim().toLowerCase();
	return q === "" ? lines : lines.filter((line) => line.toLowerCase().includes(q));
};

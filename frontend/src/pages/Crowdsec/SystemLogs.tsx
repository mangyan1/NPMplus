import { useCallback, useEffect, useRef, useState } from "react";
import Button from "react-bootstrap/Button";
import Form from "react-bootstrap/Form";
import { type CrowdsecLogsResult, getCrowdsecLogs, LOG_SOURCES, type LogSource } from "src/api/backend";
import { intl, T } from "src/locale";
import { showError } from "src/notifications";
import { filterMasked, splitRedacted } from "./maskedLogs";

// Lazy by design: the panel fetches nothing until Load logs is pressed, one
// bounded request per click. Lines reach this component already masked twice
// (host first, web app second); the client-side filter can therefore only ever
// match masked text, and each line renders as split text nodes — never HTML.
const SystemLogs = () => {
	const [source, setSource] = useState<LogSource>("agent");
	const [query, setQuery] = useState("");
	const [results, setResults] = useState<Partial<Record<LogSource, CrowdsecLogsResult>>>({});
	const [loading, setLoading] = useState(false);
	const abort = useRef<AbortController | null>(null);
	useEffect(() => () => abort.current?.abort(), []);

	const load = useCallback(async () => {
		abort.current?.abort();
		const controller = new AbortController();
		abort.current = controller;
		setLoading(true);
		try {
			const result = await getCrowdsecLogs(source, controller.signal);
			setResults((old) => ({ ...old, [source]: result }));
		} catch (error: unknown) {
			if (error instanceof DOMException && error.name === "AbortError") return;
			const message = error instanceof Error ? error.message : "";
			showError(
				intl.formatMessage({
					id:
						message === "access.denied" || message.startsWith("crowdsec.logs.")
							? message
							: "crowdsec.logs.control-unavailable",
				}),
			);
		} finally {
			setLoading(false);
		}
	}, [source]);

	const current = results[source];
	const lines = current ? filterMasked(current.lines, query) : [];
	const badge = loading
		? { cls: "bg-orange-lt", id: "crowdsec.logs.status-fetching" }
		: current
			? {
					cls: current.available ? "bg-green-lt" : "bg-secondary-lt",
					id: "crowdsec.logs.status-loaded",
					count: current.count,
				}
			: { cls: "bg-secondary-lt", id: "crowdsec.logs.status-not-loaded" };

	return (
		<div className="mt-4">
			<div className="d-flex flex-wrap align-items-center gap-2">
				<h3 className="mb-0">
					<T id="crowdsec.logs.title" />
				</h3>
				<span className={`badge ${badge.cls}`} role="status" aria-live="polite">
					{"count" in badge && badge.count !== undefined
						? intl.formatMessage({ id: badge.id }, { count: badge.count })
						: intl.formatMessage({ id: badge.id })}
				</span>
			</div>
			<p className="text-secondary mt-2 mb-3">
				<T id="crowdsec.logs.description" />
			</p>
			<div className="row g-2 align-items-center mb-3">
				<div className="col-auto">
					<Form.Select
						aria-label={intl.formatMessage({ id: "crowdsec.logs.title" })}
						value={source}
						onChange={(event) => setSource(event.target.value as LogSource)}
					>
						{LOG_SOURCES.map((value) => (
							<option key={value} value={value}>
								{intl.formatMessage({ id: `crowdsec.logs.source.${value}` })}
							</option>
						))}
					</Form.Select>
				</div>
				<div className="col-sm">
					<Form.Control
						type="text"
						value={query}
						placeholder={intl.formatMessage({ id: "crowdsec.logs.filter-placeholder" })}
						aria-label={intl.formatMessage({ id: "crowdsec.logs.filter-placeholder" })}
						onChange={(event) => setQuery(event.target.value)}
					/>
				</div>
				<div className="col-auto">
					<Button variant="primary" disabled={loading} onClick={() => void load()}>
						<T id={loading ? "crowdsec.logs.loading" : "crowdsec.logs.load"} />
					</Button>
				</div>
			</div>
			<div className="border rounded">
				{current && current.lines.length > 0 ? (
					<table className="table table-vcenter mb-0">
						<tbody>
							{lines.map((line, index) => (
								<tr key={index}>
									<td className="font-monospace small py-2" style={{ wordBreak: "break-all" }}>
										{splitRedacted(line).map((segment, segmentIndex) =>
											segment.redacted ? (
												<span key={segmentIndex} className="badge bg-yellow-lt mx-1">
													{segment.text}
												</span>
											) : (
												<span key={segmentIndex}>{segment.text}</span>
											),
										)}
									</td>
								</tr>
							))}
						</tbody>
					</table>
				) : (
					<div className="text-secondary text-center py-5">
						<T
							id={
								current && !current.available
									? "crowdsec.logs.source-unavailable"
									: "crowdsec.logs.empty"
							}
						/>
					</div>
				)}
			</div>
			{current && current.lines.length > 0 && (
				<p className="text-secondary small mt-2 mb-0">
					{intl.formatMessage(
						{ id: "crowdsec.logs.footer" },
						{ shown: lines.length, total: current.lines.length },
					)}
					{current.truncated ? intl.formatMessage({ id: "crowdsec.logs.truncated" }) : ""}
				</p>
			)}
		</div>
	);
};

export default SystemLogs;

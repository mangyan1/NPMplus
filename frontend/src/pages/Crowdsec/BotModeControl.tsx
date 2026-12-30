import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import Alert from "react-bootstrap/Alert";
import Button from "react-bootstrap/Button";
import Form from "react-bootstrap/Form";
import Modal from "react-bootstrap/Modal";
import { BOT_MODES, type BotMode, getCrowdsecBotMode, setCrowdsecBotMode } from "src/api/backend";
import { intl, T } from "src/locale";
import { applyPhase, countdownPlan, helpIdFor, modeBadgeClass } from "./botMode";

// The mode selector follows the exact idiom of the CRS observation control
// above it in this tab: server truth on a poll, a confirm modal for the only
// state-changing verb, and backend message ids mapped straight to
// translations. Nothing here asserts a mode the daemon has not reported.
const BotModeControl = () => {
	const client = useQueryClient();
	const [requested, setRequested] = useState<BotMode | null>(null);
	const [confirm, setConfirm] = useState(false);
	const [picked, setPicked] = useState<BotMode | null>(null);
	// Wall-clock anchor for the restart countdown: set the first time this tab
	// observes state=running, cleared when the daemon leaves it. The estimate
	// only shapes the displayed seconds; the daemon's state ends the window.
	const [runningAt, setRunningAt] = useState<number | null>(null);
	const [now, setNow] = useState(() => Date.now());
	const status = useQuery({
		queryKey: ["crowdsec-bot-mode"],
		queryFn: ({ signal }) => getCrowdsecBotMode(signal),
		refetchInterval: 5000,
		retry: false,
	});
	const change = useMutation({
		mutationFn: (mode: BotMode) => setCrowdsecBotMode(mode),
		onSuccess: async () => {
			setConfirm(false);
			await client.invalidateQueries({ queryKey: ["crowdsec-bot-mode"] });
			await client.invalidateQueries({ queryKey: ["audit-logs"] });
		},
	});
	const data = status.data;
	const fresh = !status.isError && !status.isRefetchError;
	const phase = !fresh ? "unavailable" : applyPhase(data, requested);
	// Track the running window from daemon truth: anchor on the first observed
	// "running", drop the anchor when it leaves. A 1s tick drives the countdown
	// display only — no local timer can end or extend the window.
	useEffect(() => {
		if (data?.state === "running") {
			setRunningAt((prev) => prev ?? Date.now());
			return;
		}
		setRunningAt(null);
	}, [data?.state]);
	useEffect(() => {
		if (runningAt === null) return;
		setNow(Date.now());
		const timer = setInterval(() => setNow(Date.now()), 1000);
		return () => clearInterval(timer);
	}, [runningAt]);
	const countdown = countdownPlan(data, runningAt, now);
	// The pending label ends on daemon truth, not on a timer: once the answer
	// agrees (or openly fails) the session-local intent is dropped.
	useEffect(() => {
		if (!data || requested === null) return;
		if (data.mode === requested || ["failed", "rollback-failed"].includes(data.state)) setRequested(null);
	}, [data, requested]);
	const allowed =
		fresh &&
		data?.available === true &&
		data.eligible &&
		data.mode !== null &&
		phase !== "applying" &&
		!countdown.active &&
		!change.isPending;
	const modeName = (mode: BotMode | null) =>
		mode === null ? "—" : intl.formatMessage({ id: `crowdsec.botmode.name.${mode}` });

	let help: string;
	switch (phase) {
		case "loading":
			help = "crowdsec.botmode.loading";
			break;
		case "unavailable":
			help = "crowdsec.bot-mode.control-unavailable";
			break;
		case "ineligible":
			help = "crowdsec.botmode.ineligible";
			break;
		case "unknown":
			help = "crowdsec.botmode.unknown";
			break;
		case "applying":
			help = "crowdsec.botmode.applying";
			break;
		default:
			help = data?.retryAfter ? "crowdsec.bot-mode.control-cooldown" : "crowdsec.botmode.current";
	}
	const showFailedAlert = phase === "failed" || phase === "rollback-failed";

	return (
		<div className="mt-4">
			<div className="d-flex flex-wrap align-items-center gap-2">
				<h3 className="mb-0">
					<T id="crowdsec.botmode.title" />
				</h3>
				<span className={`badge ${modeBadgeClass(data?.mode ?? null)}`}>{modeName(data?.mode ?? null)}</span>
			</div>
			<p className="text-secondary mt-2 mb-2">
				<T id="crowdsec.botmode.description" />
			</p>
			<div className="mb-3">
				<div className="d-flex flex-wrap align-items-center gap-2">
					<Button
						variant="primary"
						disabled={!allowed}
						onClick={() => {
							change.reset();
							setPicked(null);
							setConfirm(true);
						}}
					>
						<T id="crowdsec.botmode.change" />
					</Button>
					<span className="text-secondary" role="status" aria-live="polite">
						{phase === "applying"
							? intl.formatMessage({ id: help }, { mode: modeName(requested) })
							: phase === "ready" || phase === "applied" || showFailedAlert
								? intl.formatMessage(
										{ id: help },
										{
											mode: modeName(data?.mode ?? null),
											help: intl.formatMessage({ id: helpIdFor(data?.mode ?? null) }),
										},
									)
								: intl.formatMessage({ id: help })}
					</span>
				</div>
			</div>
			{showFailedAlert && (
				<Alert variant="danger" className="mb-0">
					<T id={`crowdsec.botmode.${phase}`} />
				</Alert>
			)}
			{countdown.active && (
				<Alert variant="info" className="d-flex align-items-center gap-3" role="status" aria-live="polite">
					<div className="spinner-border spinner-border-sm text-info flex-shrink-0" aria-hidden="true" />
					<div>
						<strong>
							{intl.formatMessage({ id: "crowdsec.botmode.countdown" }, { seconds: countdown.seconds })}
						</strong>
						<div className="small text-secondary">
							<T id="crowdsec.botmode.countdown-help" />
						</div>
					</div>
				</Alert>
			)}
			<Modal
				show={confirm}
				onHide={() => !change.isPending && setConfirm(false)}
				aria-labelledby="crowdsec-bot-mode-title"
				centered
			>
				<Modal.Header closeButton={!change.isPending}>
					<Modal.Title id="crowdsec-bot-mode-title">
						<T id="crowdsec.botmode.modal-title" />
					</Modal.Title>
				</Modal.Header>
				<Modal.Body>
					{BOT_MODES.map((mode) => {
						const pendingInstall = data?.installed ? !data.installed[mode] : false;
						return (
							<Form.Check
								key={mode}
								className="mb-3"
								type="radio"
								name="crowdsec-bot-mode"
								id={`crowdsec-bot-mode-${mode}`}
								value={mode}
								checked={picked === mode}
								disabled={change.isPending}
								onChange={() => setPicked(mode)}
								label={
									<>
										<strong>{intl.formatMessage({ id: `crowdsec.botmode.name.${mode}` })}</strong>{" "}
										{data?.mode === mode && (
											<span className="badge bg-green-lt">
												{intl.formatMessage({ id: "crowdsec.botmode.current-badge" })}
											</span>
										)}
										{pendingInstall && (
											<span className="badge bg-secondary-lt">
												{intl.formatMessage({ id: "crowdsec.botmode.not-installed" })}
											</span>
										)}
										<div className="text-secondary">
											<T id={`crowdsec.botmode.desc.${mode}`} />
										</div>
									</>
								}
							/>
						);
					})}
					<Alert variant="warning" className="mb-0" role="alert">
						<T id="crowdsec.botmode.modal-warning" />
					</Alert>
					{change.isError && (
						<Alert variant="danger" className="mt-3 mb-0">
							<T
								id={
									change.error.message.startsWith("crowdsec.bot-mode.control-")
										? change.error.message
										: "crowdsec.botmode.control-error"
								}
							/>
						</Alert>
					)}
				</Modal.Body>
				<Modal.Footer>
					<Button variant="link" disabled={change.isPending} onClick={() => setConfirm(false)}>
						<T id="cancel" />
					</Button>
					<Button
						variant="primary"
						disabled={picked === null || picked === data?.mode || change.isPending}
						onClick={() => {
							if (picked === null) return;
							setRequested(picked);
							change.mutate(picked);
						}}
					>
						{change.isPending
							? intl.formatMessage({ id: "crowdsec.botmode.applying-button" })
							: picked === null
								? intl.formatMessage({ id: "crowdsec.botmode.apply-button" })
								: intl.formatMessage({ id: "crowdsec.botmode.apply" }, { mode: modeName(picked) })}
					</Button>
				</Modal.Footer>
			</Modal>
		</div>
	);
};

export default BotModeControl;

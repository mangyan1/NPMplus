import { type ReactNode, useId } from "react";
import Alert from "react-bootstrap/Alert";
import Modal from "react-bootstrap/Modal";
import type { CrowdsecInsights, CrowdsecInsightsItem, CrowdsecMetrics } from "src/api/backend";
import { Button } from "src/components";
import { intl, T } from "src/locale";
import styles from "./Dashboard.module.css";
import { midTruncate, scenarioLabel } from "./scenarios";
import type { DashboardTab, KpiKind } from "./shared";
import { boundedCount } from "./shared";

const ItemList = ({
	title,
	items,
	renderName,
	onSelect,
}: {
	title: ReactNode;
	items: CrowdsecInsightsItem[];
	renderName?: (name: string) => ReactNode;
	onSelect?: (name: string) => void;
}) => (
	<div className="col-md-6">
		<h4>{title}</h4>
		{items.length ? (
			<div className="list-group list-group-flush">
				{items.map((item) => (
					<div key={item.name} className="list-group-item px-0 d-flex justify-content-between gap-2">
						{onSelect ? (
							<button type="button" className={styles.donutName} onClick={() => onSelect(item.name)}>
								{renderName ? renderName(item.name) : item.name}
							</button>
						) : (
							<span className="text-break">{renderName ? renderName(item.name) : item.name}</span>
						)}
						<span className="badge bg-secondary-lt flex-shrink-0">{item.count}</span>
					</div>
				))}
			</div>
		) : (
			<div className="text-secondary">
				<T id="crowdsec.insights.empty" />
			</div>
		)}
	</div>
);

const KpiDetailsModal = ({
	kind,
	insights,
	metrics,
	onClose,
	onNavigate,
	onFilterScenario,
}: {
	kind: KpiKind | null;
	insights?: CrowdsecInsights;
	metrics?: CrowdsecMetrics;
	onClose: () => void;
	onNavigate: (tab: DashboardTab) => void;
	onFilterScenario: (scenario: string) => void;
}) => {
	const titleId = useId();
	const titles: Record<KpiKind, string> = {
		attacks: "crowdsec.kpi.attacks",
		local: "crowdsec.kpi.local",
		community: "crowdsec.kpi.community",
	};
	const navigate = (tab: DashboardTab) => {
		onClose();
		onNavigate(tab);
	};
	const filterScenario = (scenario: string) => {
		onClose();
		onFilterScenario(scenario);
	};
	return (
		<Modal show={kind !== null} onHide={onClose} size="lg" centered aria-labelledby={titleId}>
			<Modal.Header closeButton>
				<Modal.Title>
					{kind ? (
						<span id={titleId}>
							<T id={titles[kind]} />
						</span>
					) : null}
				</Modal.Title>
			</Modal.Header>
			<Modal.Body>
				{kind === "attacks" && (
					<>
						<div className="h2 mb-3">
							{typeof insights?.alertCount === "number"
								? `${intl.formatNumber(insights.alertCount)}${insights.sampled ? "+" : ""}`
								: "—"}{" "}
							<span className="text-secondary fs-5">
								<T id="crowdsec.insights.alert-count" />
							</span>
						</div>
						<div className="row g-4">
							<ItemList
								title={<T id="crowdsec.insights.scenarios" />}
								items={insights?.topScenarios ?? []}
								// readable label, exact ID on hover, click narrows the
								// activity tab to that scenario
								renderName={(name) => (
									<span title={name}>
										{scenarioLabel(name)}
										{name !== scenarioLabel(name) && (
											<span className="text-secondary small ms-1">({midTruncate(name, 28)})</span>
										)}
									</span>
								)}
								onSelect={filterScenario}
							/>
							<ItemList
								title={<T id="crowdsec.insights.countries" />}
								items={insights?.topCountries ?? []}
							/>
							<ItemList title={<T id="crowdsec.insights.asns" />} items={insights?.topAsns ?? []} />
							<ItemList title={<T id="crowdsec.insights.ips" />} items={insights?.topIps ?? []} />
							<ItemList title={<T id="crowdsec.insights.targets" />} items={insights?.topTargets ?? []} />
						</div>
					</>
				)}
				{kind === "local" && (
					<>
						<p>
							<T id="crowdsec.kpi.local-help" />
						</p>
						<div className="h1">
							{boundedCount(insights?.localActiveDecisions, insights?.localActiveDecisionsTruncated)}
						</div>
					</>
				)}
				{kind === "community" && (
					<>
						<Alert variant="info">
							<T id="crowdsec.kpi.community-help" />
						</Alert>
						<div className="h1">
							{typeof metrics?.communityActiveDecisions === "number"
								? intl.formatNumber(metrics.communityActiveDecisions)
								: "—"}
						</div>
						{metrics?.decisionOrigins
							?.filter((item) => ["capi", "lists"].includes(item.name))
							.map((item) => (
								<div key={item.name} className="d-flex justify-content-between border-top py-2">
									<span>{item.name.toUpperCase()}</span>
									<strong>{intl.formatNumber(item.count)}</strong>
								</div>
							))}
					</>
				)}
			</Modal.Body>
			<Modal.Footer>
				<Button onClick={onClose}>
					<T id="action.close" />
				</Button>
				{kind === "attacks" && (
					<Button actionType="primary" onClick={() => navigate("activity")}>
						<T id="crowdsec.tabs.activity" />
					</Button>
				)}
				{kind === "local" && (
					<Button actionType="primary" onClick={() => navigate("bans")}>
						<T id="crowdsec.tabs.bans" />
					</Button>
				)}
			</Modal.Footer>
		</Modal>
	);
};

export default KpiDetailsModal;

export function DataSourceBadge({ source }: { source: "live" | "fixture" }) {
  return <span className={`source-badge ${source}`} title={source === "live" ? "Connected to the OpsPilot API" : "Showing deterministic fixture data"}><span aria-hidden="true" />{source === "live" ? "live API" : "fixture mode"}</span>;
}

export function LoadingLine() {
  return <span className="loading-line" role="status">Checking API…</span>;
}

export function Notice({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "warning" | "good" }) {
  return <div className={`notice ${tone}`}>{children}</div>;
}

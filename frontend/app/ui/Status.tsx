export type DataSource = "live" | "connected" | "fixture";

export function DataSourceBadge({ source }: { source: DataSource }) {
  const label =
    source === "live"
      ? "live workflow"
      : source === "connected"
        ? "API connected / preview"
        : "fixture mode";
  const title =
    source === "live"
      ? "Showing a workflow returned by the OpsPilot API"
      : source === "connected"
        ? "The API responded, but this view is still a read-only preview"
        : "Showing deterministic fixture data because the API is unavailable";
  return <span className={`source-badge ${source}`} title={title}><span aria-hidden="true" />{label}</span>;
}

export function LoadingLine() {
  return <span className="loading-line" role="status">Checking API…</span>;
}

export function Notice({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "warning" | "good" }) {
  return <div className={`notice ${tone}`}>{children}</div>;
}

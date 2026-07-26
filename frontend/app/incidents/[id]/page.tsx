import type { Metadata } from "next";
import { IncidentDetail } from "../../ui/IncidentDetail";

export const metadata: Metadata = {
  title: "TKT–0001",
  description: "Evidence, diagnosis, and human approval boundary for an active incident.",
};

export default function IncidentPage() {
  return <IncidentDetail />;
}

import type { Metadata } from "next";
import { IncidentDetail } from "../../ui/IncidentDetail";

export const metadata: Metadata = {
  title: "Incident record",
  description:
    "Evidence, diagnosis, and human approval boundary for a deterministic incident.",
};

export default async function IncidentPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <IncidentDetail key={id} ticketId={id} />;
}

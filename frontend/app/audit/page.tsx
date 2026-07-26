import type { Metadata } from "next";
import { AuditTrail } from "../ui/AuditTrail";

export const metadata: Metadata = { title: "Audit trail", description: "Immutable incident and tool-call evidence timeline." };

export default function AuditPage() {
  return <AuditTrail />;
}

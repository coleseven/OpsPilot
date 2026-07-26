import type { Metadata } from "next";
import { SimulatorConsole } from "../ui/SimulatorConsole";

export const metadata: Metadata = { title: "Simulator", description: "Deterministic five-fault operations simulator." };

export default function SimulatorPage() {
  return <SimulatorConsole />;
}

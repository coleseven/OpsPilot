import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "./ui/AppShell";

export const metadata: Metadata = {
  title: {
    default: "OpsPilot · Incident Operations",
    template: "%s · OpsPilot",
  },
  description:
    "A deterministic, evidence-first IT operations copilot with explicit human approval.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>
        <a className="skip-link" href="#main-content">Skip to content</a>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}

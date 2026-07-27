"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const navigation = [
  { href: "/", label: "Command", mark: "01" },
  { href: "/incidents/20000000-0000-4000-8000-000000000001", label: "Incident", mark: "02" },
  { href: "/simulator", label: "Simulator", mark: "03" },
  { href: "/audit", label: "Audit", mark: "04" },
  { href: "/evaluation", label: "Evaluation", mark: "05" },
  { href: "/security", label: "Security", mark: "06" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="app-shell">
      <header className="topbar">
        <Link className="brand" href="/" aria-label="OpsPilot command center">
          <span className="brand-mark" aria-hidden="true">OP</span><span>OpsPilot</span>
        </Link>
        <div className="environment"><span className="signal" aria-hidden="true" />deterministic local</div>
        <div className="operator"><span className="eyebrow">operator</span><span>Human control</span></div>
      </header>
      <div className="workspace">
        <nav className="sidebar" aria-label="Primary navigation">
          <p className="nav-label">Console</p>
          {navigation.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href.split("/").slice(0, 2).join("/"));
            return <Link className={`nav-link${active ? " active" : ""}`} href={item.href} key={item.href} aria-current={active ? "page" : undefined}><span>{item.mark}</span>{item.label}</Link>;
          })}
          <div className="sidebar-foot"><span className="eyebrow">safety posture</span><strong>Human-gated</strong><p>No runtime shell. Every change requires exact approval.</p></div>
        </nav>
        <main id="main-content" tabIndex={-1}>{children}</main>
      </div>
    </div>
  );
}

"use client";

import { useEffect, useState } from "react";
import { faultFamilies, fixtureState, readJson, sendJson, type FaultFamily, type SimulatorState } from "@/lib/opspilot";
import { DataSourceBadge, Notice } from "./Status";

export function SimulatorConsole() {
  const [state, setState] = useState(fixtureState);
  const [source, setSource] = useState<"live" | "fixture">("fixture");
  const [selected, setSelected] = useState<FaultFamily>("stale_dns_record");
  const [credential, setCredential] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const unlocked = source === "live" && credential.trim().length >= 16 && !busy;

  useEffect(() => {
    const controller = new AbortController();
    readJson<SimulatorState>("/api/simulator/state", fixtureState, controller.signal).then((result) => { setState(result.data); setSource(result.source); }).catch(() => undefined);
    return () => controller.abort();
  }, []);

  async function mutate(path: string) {
    setBusy(true);
    setMessage(undefined);
    try {
      await sendJson(path, { adminToken: credential });
      const response = await fetch("/api/simulator/state", { headers: { Accept: "application/json" }, cache: "no-store" });
      if (!response.ok) throw new Error(`State refresh returned ${response.status}`);
      setState(await response.json() as SimulatorState);
      setMessage("Simulator state updated by the live API.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Simulator request failed.");
    } finally {
      setCredential("");
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <section className="page-heading compact"><div><p className="eyebrow">deterministic lab</p><h1>Fault simulator</h1><p className="lede">Exercise exactly five supported v1 fault families without touching production infrastructure.</p></div><DataSourceBadge source={source} /></section>
      <Notice tone="warning"><strong>Privileged controls.</strong> Fault injection and reset mutate simulator state. They require a deliberately entered operator credential.</Notice>
      <section className="simulator-grid">
        <div className="panel fault-selector">
          <div className="panel-title"><div><p className="eyebrow">scenario library</p><h2>Select one fault</h2></div><span className="count">5 total</span></div>
          <div className="fault-list" role="radiogroup" aria-label="Fault family">
            {faultFamilies.map((fault, index) => <label className={`fault-option${selected === fault.id ? " selected" : ""}`} key={fault.id}><input type="radio" name="fault" value={fault.id} checked={selected === fault.id} onChange={() => setSelected(fault.id)} /><span className="queue-index">{String(index + 1).padStart(2, "0")}</span><span><strong>{fault.name}</strong><small>{fault.description}</small></span></label>)}
          </div>
        </div>
        <aside className="panel simulator-control">
          <p className="eyebrow">current state</p><div className="state-display"><span className="signal alert" aria-hidden="true" /><strong>{state.active_fault?.replaceAll("_", " ") ?? "healthy baseline"}</strong><small>revision {state.state_revision}</small></div>
          <dl className="facts"><div><dt>Assets</dt><dd>{state.asset_count}</dd></div><div><dt>Tickets</dt><dd>{state.ticket_count}</dd></div><div><dt>Events</dt><dd>{state.event_count}</dd></div></dl>
          <hr />
          <label className="field-label" htmlFor="sim-token">Privileged simulator credential</label>
          <input id="sim-token" type="password" value={credential} onChange={(event) => setCredential(event.target.value)} autoComplete="off" placeholder="Required to enable mutation" />
          <p className="field-help">Kept only in component memory. It is never persisted.</p>
          <button type="button" className="danger-action" disabled={!unlocked} onClick={() => mutate(`/api/simulator/faults/${selected}`)}>{busy ? "Request in progress…" : `Inject ${faultFamilies.find((fault) => fault.id === selected)?.name}`}</button>
          <button type="button" className="secondary-action" disabled={!unlocked} onClick={() => mutate("/api/simulator/reset")}>Reset to healthy baseline</button>
          {!unlocked && <p className="disabled-note">{source === "fixture" ? "Fixture mode — mutation controls are disabled and no action is simulated." : "Privileged actions locked."}</p>}
          {message && <p className="demo-note" role="status">{message}</p>}
        </aside>
      </section>
    </div>
  );
}

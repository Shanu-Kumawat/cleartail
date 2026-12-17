import { useState } from "react";
import sampleCascade from "../../contracts/fixtures/sample_cascade.json";

type Tab = "radar" | "gatehold" | "cedar";
type Mode = "delhi_meltdown" | "live" | "clear_morning";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

export default function App() {
  const [tab, setTab] = useState<Tab>("radar");
  const [mode, setMode] = useState<Mode>("delhi_meltdown");

  // Starter fixture data — Person 4: replace with live fetch when VITE_API_BASE_URL is set
  const data = sampleCascade;

  return (
    <div className="shell">
      <header className="topbar">
        <div>
          <span className="eyebrow">ZERO-LOGIN DEMO · WINTER HACKS 2026</span>
          <h1>ClearTail</h1>
          <p className="subtitle">
            The departure board looks at your sky. ClearTail tracks your plane&apos;s previous sky.
          </p>
        </div>
        <div className="mode-bar">
          {(["delhi_meltdown", "live", "clear_morning"] as Mode[]).map((m) => (
            <button
              key={m}
              className={mode === m ? "pill active" : "pill"}
              onClick={() => setMode(m)}
            >
              {m === "delhi_meltdown"
                ? "Replay: Delhi CAT-III"
                : m === "live"
                  ? "Live NOAA METAR"
                  : "Replay: Clear Morning"}
            </button>
          ))}
        </div>
      </header>

      <nav className="tabs">
        <button className={tab === "radar" ? "tab active" : "tab"} onClick={() => setTab("radar")}>
          1. Cascade Radar
        </button>
        <button className={tab === "gatehold" ? "tab active" : "tab"} onClick={() => setTab("gatehold")}>
          2. GateHold Loop
        </button>
        <button className={tab === "cedar" ? "tab active" : "tab"} onClick={() => setTab("cedar")}>
          3. Cedar Safety &amp; Cost Trace
        </button>
        <span className="badge-env">
          {API_BASE ? `API: ${API_BASE}` : "MOCK CONTRACT MODE (contracts/fixtures)"}
        </span>
      </nav>

      <main className="panel">
        {tab === "radar" && (
          <section>
            <div className="banner">
              <div>
                <strong>
                  {data.flight} ({data.route}) · Tail {data.tail_reg}
                </strong>
                <div className="meta">
                  Airline Board: <b>{data.airline_board_status}</b> · ClearTail Prediction:{" "}
                  <b>+{data.projected_delay_min} min</b> ({data.recommendation})
                </div>
              </div>
              <div className="badges">
                <span className="tag">{data.provenance.weather}</span>
                <span className="tag">{data.provenance.rotation}</span>
              </div>
            </div>

            <div className="hops">
              {data.hops.map((h) => (
                <div key={h.hop} className={h.lvp_active ? "hop-card alert" : "hop-card"}>
                  <div className="hop-head">
                    <span>Hop {h.hop} · {h.airport}</span>
                    <span>{h.scheduled_ist} IST</span>
                  </div>
                  <div className="hop-city">{h.city}</div>
                  <div className="hop-meta">
                    RVR: {h.rvr_m}m {h.lvp_active ? "(LVP ACTIVE)" : "(Clear)"}
                  </div>
                  <div className="hop-delay">Propagated: +{h.propagated_delay_min} min</div>
                </div>
              ))}
            </div>
            <p className="todo-note">
              TODO (Person 4): Build the interactive 3-hop SVG tail lineage graph, 11-airport LVP strip,
              and wire to <code>GET /v1/cascade?flight=...&amp;mode={mode}</code>.
            </p>
          </section>
        )}

        {tab === "gatehold" && (
          <section>
            <h2>GateHold — Step Functions waitForTaskToken Loop</h2>
            <p className="todo-note">
              TODO (Person 4): Wire <code>POST /v1/gatehold</code>, live execution status badge,
              15-second demo accelerator, Switch / Keep / Alert Family buttons, and inline Amazon Polly
              (Kajal HI/EN) audio player.
            </p>
          </section>
        )}

        {tab === "cedar" && (
          <section>
            <h2>Strands Co-Pilot &amp; Fail-Closed AWS Cedar Audit Trace</h2>
            <div className="alts">
              {data.alternatives.map((alt) => (
                <div
                  key={alt.flight}
                  className={alt.cedar_decision === "DENY" ? "alt-card deny" : "alt-card allow"}
                >
                  <div className="hop-head">
                    <strong>
                      {alt.flight} · {alt.departure_ist} IST (Origin: {alt.upstream_origin})
                    </strong>
                    <span className="decision">{alt.cedar_decision}</span>
                  </div>
                  <div className="hop-meta">
                    Policy: <code>{alt.cedar_policy_id}</code> · Fare delta: +₹{alt.fare_delta_inr}
                  </div>
                  <div>{alt.cedar_reason}</div>
                </div>
              ))}
            </div>
            <p className="todo-note">
              TODO (Person 4): Add English/Hindi Strands Co-Pilot chat input wired to{" "}
              <code>POST /v1/copilot</code> and live CloudWatch latency + rupee-per-flight readout from{" "}
              <code>GET /v1/audit</code>.
            </p>
          </section>
        )}
      </main>
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import {
  getApiBase,
  getGateHold,
  releaseGate1Recovery,
  releaseGate2Decision,
  startGateHold,
  synthesizeVoiceAlert,
} from "../api/cleartailClient";
import type {
  CascadeResponse,
  GateHoldDecisionPayload,
  GateHoldState,
  VoiceLang,
  VoiceResponse,
} from "../types/cleartail";

interface GateHoldTabProps {
  cascade: CascadeResponse;
  autoTriggerToken: number;
  onHoldCreated: (holdId: string) => void;
  onAuditChanged: () => void;
}

const TERMINAL_STATES = new Set([
  "GREEN_LIGHT_TO_LEAVE",
  "ACTION_APPROVED_AND_NOTIFIED",
  "BLOCKED_BY_CEDAR",
  "TIMED_OUT_SAFE_REMINDER",
]);

function playSoftAudioChime(): void {
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(587.33, ctx.currentTime);
    osc.frequency.setValueAtTime(880, ctx.currentTime + 0.14);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.45);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.46);
  } catch {
    /* ignore audio context restrictions */
  }
}

export function GateHoldTab({
  cascade,
  autoTriggerToken,
  onHoldCreated,
  onAuditChanged,
}: GateHoldTabProps) {
  const [hold, setHold] = useState<GateHoldState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Advanced policy test inputs (tucked cleanly inside expandable section)
  const [selectedAlt, setSelectedAlt] = useState<string>(
    cascade.alternatives[1]?.flight ?? cascade.alternatives[0]?.flight ?? "QP-1402"
  );
  const [maxBudgetInr, setMaxBudgetInr] = useState<number>(4500);
  const [familyConsent, setFamilyConsent] = useState<boolean>(true);
  const [localHourIst, setLocalHourIst] = useState<number>(9);
  const [metarAgeMin, setMetarAgeMin] = useState<number>(12);

  // Polly Kajal voice alert
  const [voiceLang, setVoiceLang] = useState<VoiceLang>("hi-IN");
  const [voiceResult, setVoiceResult] = useState<VoiceResponse | null>(null);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const [voiceLoading, setVoiceLoading] = useState(false);

  const pollTimerRef = useRef<number | null>(null);

  const upstreamAirport = cascade.hops[0]?.airport ?? "VIDP";
  const upstreamCity = cascade.hops[0]?.city ?? "Delhi";
  const upstreamRvr = cascade.hops[0]?.rvr_m ?? 125;

  const stopPolling = () => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  useEffect(() => () => stopPolling(), []);

  const refreshHold = async (holdId: string): Promise<GateHoldState> => {
    const latest = await getGateHold(holdId);
    setHold(latest);
    if (TERMINAL_STATES.has(latest.status)) {
      stopPolling();
      onAuditChanged();
    }
    return latest;
  };

  const beginPolling = (holdId: string) => {
    stopPolling();
    pollTimerRef.current = window.setInterval(() => {
      void refreshHold(holdId).catch(() => {
        /* continue polling on transient errors */
      });
    }, 1200);
  };

  const handleStart = async () => {
    setError(null);
    setBusy(true);
    try {
      const created = await startGateHold({
        flight: cascade.flight,
        upstream_airport: upstreamAirport,
        delay_threshold_min: 90,
        demo_mode: true,
        gate2_timeout_seconds: 45,
      });
      setHold(created);
      onHoldCreated(created.hold_id);
      if (!created.simulated_local) {
        beginPolling(created.hold_id);
        await refreshHold(created.hold_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start flight watch");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (autoTriggerToken > 0) {
      void handleStart();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoTriggerToken]);

  const handleGate1Release = async (projectedDelayMin: number, rvrM: number) => {
    if (!hold) return;
    setError(null);
    setBusy(true);
    try {
      await releaseGate1Recovery(hold.hold_id, {
        projected_delay_min: projectedDelayMin,
        rvr_m: rvrM,
        telemetry_source: cascade.provenance.weather,
      });
      await new Promise((r) => window.setTimeout(r, 400));
      await refreshHold(hold.hold_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update weather status");
    } finally {
      setBusy(false);
    }
  };

  const handle15sDemoAccelerator = async () => {
    setError(null);
    setBusy(true);
    try {
      const created = await startGateHold({
        flight: cascade.flight,
        upstream_airport: upstreamAirport,
        delay_threshold_min: 90,
        demo_mode: true,
        gate2_timeout_seconds: 45,
      });
      setHold(created);
      onHoldCreated(created.hold_id);

      let active = created;
      for (let i = 0; i < 10 && !active.awaiting_gate1_data; i++) {
        await new Promise((r) => window.setTimeout(r, 600));
        active = await refreshHold(created.hold_id);
      }

      if (active.awaiting_gate1_data) {
        await releaseGate1Recovery(created.hold_id, {
          projected_delay_min: Math.max(cascade.projected_delay_min, 135),
          rvr_m: upstreamRvr,
          telemetry_source: "REPLAY_ARCHIVE",
        });
        for (let i = 0; i < 8; i++) {
          await new Promise((r) => window.setTimeout(r, 600));
          const next = await refreshHold(created.hold_id);
          if (next.awaiting_gate2_human) break;
        }
        if (!created.simulated_local) {
          beginPolling(created.hold_id);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Quick demo failed");
    } finally {
      setBusy(false);
    }
  };

  const handleGate2Decision = async (
    choice: GateHoldDecisionPayload["choice"],
    overrideAlt?: string
  ) => {
    if (!hold) return;
    setError(null);
    setBusy(true);
    const altFlight = overrideAlt ?? selectedAlt;
    const alt =
      cascade.alternatives.find((a) => a.flight === altFlight) ?? cascade.alternatives[0];

    try {
      await releaseGate2Decision(hold.hold_id, {
        choice,
        alternative_flight: choice === "switch" ? alt.flight : cascade.flight,
        upstream_min_rvr_m: choice === "switch" ? alt.upstream_min_rvr_m : upstreamRvr,
        touches_lvp_hub: choice === "switch" ? alt.touches_lvp_hub : false,
        fare_delta_inr: choice === "switch" ? alt.fare_delta_inr : 0,
        max_budget_inr: maxBudgetInr,
        family_alert_consent: familyConsent,
        local_hour_ist: localHourIst,
        metar_age_min: metarAgeMin,
      });
      await new Promise((r) => window.setTimeout(r, 500));
      await refreshHold(hold.hold_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save your choice");
    } finally {
      setBusy(false);
    }
  };

  const defaultVoiceText =
    voiceLang === "hi-IN"
      ? `ClearTail सूचना: आपकी फ़्लाइट ${cascade.flight} (${cascade.route}) लगभग ${cascade.projected_delay_min} मिनट लेट है क्योंकि विमान ${upstreamCity} कोहरे में फंसा है। कृपया घर पर रुकें।`
      : `ClearTail alert for ${cascade.flight} (${cascade.route}): fog in ${upstreamCity} is delaying your plane by about ${cascade.projected_delay_min} minutes. Please stay home for now.`;

  const handlePlayVoice = async () => {
    setVoiceLoading(true);
    setVoiceNote(null);
    try {
      const resp = await synthesizeVoiceAlert({
        text: defaultVoiceText,
        lang: voiceLang,
        flight: cascade.flight,
        notify_family: familyConsent,
      });
      setVoiceResult(resp);

      if (resp.fallback_browser_tts) {
        const voices =
          typeof window !== "undefined" && "speechSynthesis" in window
            ? window.speechSynthesis.getVoices()
            : [];
        if (voices.length > 0) {
          window.speechSynthesis.cancel();
          const utter = new SpeechSynthesisUtterance(resp.text);
          utter.lang = voiceLang;
          window.speechSynthesis.speak(utter);
          setVoiceNote("Playing voice preview locally.");
        } else {
          playSoftAudioChime();
          setVoiceNote(
            "Audio chime played (live MP3 audio plays once AWS Polly backend is connected)."
          );
        }
      }
    } finally {
      setVoiceLoading(false);
    }
  };

  const step1Done = Boolean(hold && !hold.awaiting_gate1_data && hold.status !== "STARTING");
  const step2Active = Boolean(hold?.awaiting_gate2_human);
  const terminal = Boolean(hold && TERMINAL_STATES.has(hold.status));

  return (
    <div className="page-stack gatehold-page">
      <div className="page-header">
        <div>
          <h1>hold-at-home watch</h1>
          <p className="muted-sm">
            watch {upstreamCity.toLowerCase()} fog for {cascade.flight}; move only when the evidence clears.
          </p>
        </div>
        <div className="header-actions">
          <button type="button" className="btn-primary" onClick={handleStart} disabled={busy}>
            start watch
          </button>
          <button
            type="button"
            className="btn-accent"
            onClick={handle15sDemoAccelerator}
            disabled={busy}
          >
            quick demo
          </button>
        </div>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {/* Simple 3-step traveler progress */}
      <ol className="gate-progress" aria-label="gate hold progress">
        <li className={hold?.awaiting_gate1_data ? "active" : step1Done ? "done" : ""}>
          <span>01</span>
          <div>
            <strong>watch fog</strong>
            <p>
              {!hold
                ? "not started"
                : hold.awaiting_gate1_data
                  ? `waiting for ${upstreamCity.toLowerCase()}`
                  : `+${hold.projected_delay_min ?? cascade.projected_delay_min} min confirmed`}
            </p>
          </div>
        </li>
        <li className={step2Active ? "active" : terminal ? "done" : ""}>
          <span>02</span>
          <div>
            <strong>choose</strong>
            <p>
              {step2Active
                ? "decision required"
                : hold?.status === "GREEN_LIGHT_TO_LEAVE"
                  ? "small delay, leave now"
                  : terminal
                    ? "recorded"
                    : "locked until gate one"}
            </p>
          </div>
        </li>
        <li className={hold?.status === "BLOCKED_BY_CEDAR" ? "deny" : terminal ? "done" : ""}>
          <span>03</span>
          <div>
            <strong>cedar alert</strong>
            <p>
              {hold?.status === "BLOCKED_BY_CEDAR"
                ? "blocked by policy"
                : hold?.status === "ACTION_APPROVED_AND_NOTIFIED"
                  ? "approved and notified"
                  : hold?.status === "GREEN_LIGHT_TO_LEAVE"
                    ? "green light sent"
                    : "pending"}
            </p>
          </div>
        </li>
      </ol>

      <div className="gatehold-layout">
        <section className="gatehold-actions" aria-label="traveler actions">
          {!hold && (
            <div className="hold-section hold-ready">
              <span className="section-kicker">ready</span>
              <h2>{cascade.flight} can be watched without login.</h2>
              <p>
                use <b>start watch</b> for the normal flow, or <b>quick demo</b> to jump directly to the decision point.
              </p>
            </div>
          )}

          {hold?.awaiting_gate1_data && (
            <div className="hold-section">
              <span className="section-kicker">gate 01 · weather</span>
              <h2>waiting for {upstreamCity.toLowerCase()} visibility</h2>
              <p>the cloud workflow normally releases itself. for the demo, choose the next archived branch.</p>
              <div className="action-bar">
                <button
                  type="button"
                  className="btn-danger"
                  disabled={busy}
                  onClick={() =>
                    handleGate1Release(Math.max(cascade.projected_delay_min, 135), upstreamRvr)
                  }
                >
                  fog persists · +{Math.max(cascade.projected_delay_min, 135)}m
                </button>
                <button
                  type="button"
                  className="btn-success"
                  disabled={busy}
                  onClick={() => handleGate1Release(20, 1800)}
                >
                  fog clears · +20m
                </button>
              </div>
            </div>
          )}

          {hold?.awaiting_gate2_human && (
            <div className="hold-section">
              <span className="section-kicker">gate 02 · traveler decision</span>
              <h2>+{hold.projected_delay_min ?? cascade.projected_delay_min} min. choose the next move.</h2>
              <p>cedar checks the origin weather, fare ceiling, consent, quiet hours, and evidence age before any side effect.</p>

              <div className="decision-ledger">
                {cascade.alternatives.map((alternative) => (
                  <div
                    key={alternative.flight}
                    className={`decision-row ${alternative.cedar_decision === "DENY" ? "deny" : "allow"}`}
                  >
                    <div>
                      <strong>{alternative.flight}</strong>
                      <span>{alternative.departure_ist} IST · plane from {alternative.upstream_origin}</span>
                    </div>
                    <span className="decision-fare">+₹{alternative.fare_delta_inr}</span>
                    <span className={`status-pill ${alternative.cedar_decision === "DENY" ? "deny" : "allow"}`}>
                      {alternative.cedar_decision === "DENY" ? "fog risk" : "clear"}
                    </span>
                    <button
                      type="button"
                      className={alternative.cedar_decision === "DENY" ? "btn-secondary" : "btn-primary"}
                      disabled={busy}
                      onClick={() => {
                        setSelectedAlt(alternative.flight);
                        void handleGate2Decision("switch", alternative.flight);
                      }}
                    >
                      {alternative.cedar_decision === "DENY" ? "test deny" : "switch"}
                    </button>
                  </div>
                ))}
              </div>

              <div className="action-bar secondary-actions">
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={busy}
                  onClick={() => void handleGate2Decision("keep")}
                >
                  keep current flight
                </button>
                <button
                  type="button"
                  className="btn-accent"
                  disabled={busy}
                  onClick={() => void handleGate2Decision("notify_family")}
                >
                  alert pickup contact
                </button>
              </div>
            </div>
          )}

          {hold && terminal && (
            <div className={`hold-section terminal-section ${hold.status === "BLOCKED_BY_CEDAR" ? "deny" : "allow"}`}>
              <span className="section-kicker">terminal state</span>
              <h2>
                {hold.status === "BLOCKED_BY_CEDAR"
                  ? "cedar blocked this action"
                  : hold.status === "GREEN_LIGHT_TO_LEAVE"
                    ? "green light: leave for the airport"
                    : hold.status === "TIMED_OUT_SAFE_REMINDER"
                      ? "timed out; safe reminder sent"
                      : "confirmed and notification sent"}
              </h2>
              <p>{hold.cedar_result?.reason || hold.timeline[hold.timeline.length - 1]?.detail}</p>
              <button type="button" className="btn-secondary" onClick={() => void handleStart()}>
                start another watch
              </button>
            </div>
          )}

          <div className="hold-section voice-section">
            <div className="section-head-row">
              <div>
                <span className="section-kicker">voice alert</span>
                <h2>family message preview</h2>
              </div>
              <div className="mode-switch">
                {(["hi-IN", "en-IN"] as VoiceLang[]).map((lang) => (
                  <button
                    key={lang}
                    type="button"
                    className={voiceLang === lang ? "mode-btn active" : "mode-btn"}
                    onClick={() => setVoiceLang(lang)}
                  >
                    {lang === "hi-IN" ? "हिन्दी" : "english"}
                  </button>
                ))}
              </div>
            </div>

            <p className="voice-preview">{defaultVoiceText}</p>

            <div className="action-bar">
              <button type="button" className="btn-primary" onClick={handlePlayVoice} disabled={voiceLoading}>
                {voiceLoading ? "preparing audio" : "play voice alert"}
              </button>
              {voiceNote && <span className="muted-xs">{voiceNote}</span>}
            </div>

            {voiceResult?.audio_url && <audio controls src={voiceResult.audio_url} />}
          </div>
        </section>

        <aside className="gatehold-side" aria-label="hold evidence and controls">
          <section className="activity-ledger">
            <h2>activity</h2>
            {hold ? (
              <ul>
                {hold.timeline.map((event, index) => (
                  <li key={`${event.at}-${index}`}>
                    <div>
                      <strong>{event.state.replace(/_/g, " ").toLowerCase()}</strong>
                      <span>{new Date(event.at).toLocaleTimeString()}</span>
                    </div>
                    <p>{event.detail}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted-sm">workflow events appear after the watch starts.</p>
            )}
          </section>

          <details className="judge-controls">
            <summary>judge controls</summary>
            <div className="judge-controls-body">
              <div className="kv-list">
                <div>
                  <span>backend</span>
                  <code>{getApiBase() ? "aws step functions" : "local simulation"}</code>
                </div>
                {hold && (
                  <div>
                    <span>hold id</span>
                    <code>{hold.hold_id}</code>
                  </div>
                )}
              </div>

              <div className="form-grid">
                <label className="field">
                  <span>max budget inr</span>
                  <input
                    type="number"
                    value={maxBudgetInr}
                    onChange={(event) => setMaxBudgetInr(Number(event.target.value) || 0)}
                  />
                </label>
                <label className="field">
                  <span>local hour ist</span>
                  <input
                    type="number"
                    min={0}
                    max={23}
                    value={localHourIst}
                    onChange={(event) => setLocalHourIst(Number(event.target.value) || 0)}
                  />
                </label>
                <label className="field">
                  <span>weather age min</span>
                  <input
                    type="number"
                    min={0}
                    max={240}
                    value={metarAgeMin}
                    onChange={(event) => setMetarAgeMin(Number(event.target.value) || 0)}
                  />
                </label>
              </div>

              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={familyConsent}
                  onChange={(event) => setFamilyConsent(event.target.checked)}
                />
                <span>family alert consent</span>
              </label>
            </div>
          </details>
        </aside>
      </div>
    </div>
  );
}

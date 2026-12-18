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
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Flight Watch &amp; Family Alerts</h1>
          <p className="muted-sm">
            Stay comfortably at home while ClearTail watches {upstreamCity}&apos;s fog for{" "}
            <b>{cascade.flight}</b> and notifies you when to move or switch.
          </p>
        </div>
        <div className="header-actions">
          <button type="button" className="btn-primary" onClick={handleStart} disabled={busy}>
            Start Watching {cascade.flight}
          </button>
          <button
            type="button"
            className="btn-accent"
            onClick={handle15sDemoAccelerator}
            disabled={busy}
          >
            ⚡ Quick Demo (Skip to Choice)
          </button>
        </div>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {/* Simple 3-Step Traveler Progress */}
      <div className="steps-3">
        <div className={`sfn-step ${hold?.awaiting_gate1_data ? "active" : step1Done ? "done" : ""}`}>
          <span className="sfn-num">1</span>
          <div>
            <strong>Watching {upstreamCity} Weather</strong>
            <div className="muted-xs">
              {!hold
                ? "Click Start Watching above"
                : hold.awaiting_gate1_data
                  ? `Waiting for ${upstreamCity} visibility update`
                  : `Updated: +${hold.projected_delay_min ?? cascade.projected_delay_min} min delay`}
            </div>
          </div>
        </div>

        <div className={`sfn-step ${step2Active ? "active" : terminal ? "done" : ""}`}>
          <span className="sfn-num">2</span>
          <div>
            <strong>Choose What To Do</strong>
            <div className="muted-xs">
              {step2Active
                ? "Pick an option below"
                : hold?.status === "GREEN_LIGHT_TO_LEAVE"
                  ? "Delay is small — head to airport!"
                  : terminal
                    ? "Choice recorded"
                    : "Unlocks if delay > 90 min"}
            </div>
          </div>
        </div>

        <div
          className={`sfn-step ${
            hold?.status === "BLOCKED_BY_CEDAR" ? "deny" : terminal ? "allow" : ""
          }`}
        >
          <span className="sfn-num">3</span>
          <div>
            <strong>Safety Check &amp; Alert</strong>
            <div className="muted-xs">
              {hold?.status === "BLOCKED_BY_CEDAR"
                ? "Blocked for your safety (fog/rule)"
                : hold?.status === "ACTION_APPROVED_AND_NOTIFIED"
                  ? "Approved & alerts sent"
                  : hold?.status === "GREEN_LIGHT_TO_LEAVE"
                    ? "Green light sent!"
                    : "Pending"}
            </div>
          </div>
        </div>
      </div>

      {/* Interactive Main Panel */}
      <div className="grid-12">
        <div className="col-7 stack-col">
          {!hold && (
            <div className="panel-card">
              <h3>Ready to Watch {cascade.flight}</h3>
              <p className="muted-sm" style={{ marginTop: 6 }}>
                Click <b>Start Watching</b> to monitor weather in {upstreamCity}, or click{" "}
                <b>⚡ Quick Demo</b> to jump straight to choosing a backup flight.
              </p>
            </div>
          )}

          {hold?.awaiting_gate1_data && (
            <div className="panel-card">
              <h3>Step 1: Waiting for {upstreamCity} Weather Update</h3>
              <p className="muted-sm" style={{ marginTop: 6 }}>
                Normally this waits automatically in the cloud until {upstreamCity} clears. For a
                quick test, simulate what happens next:
              </p>
              <div className="action-bar" style={{ marginTop: 12 }}>
                <button
                  type="button"
                  className="btn-danger"
                  disabled={busy}
                  onClick={() =>
                    handleGate1Release(Math.max(cascade.projected_delay_min, 135), upstreamRvr)
                  }
                >
                  Fog Still Heavy (+{Math.max(cascade.projected_delay_min, 135)}m Delay)
                </button>
                <button
                  type="button"
                  className="btn-success"
                  disabled={busy}
                  onClick={() => handleGate1Release(20, 1800)}
                >
                  Fog Cleared Quickly (+20m · Green Light)
                </button>
              </div>
            </div>
          )}

          {hold?.awaiting_gate2_human && (
            <div className="panel-card">
              <h3>Step 2: Delay is +{hold.projected_delay_min ?? 135} min — What would you like to do?</h3>
              <p className="muted-sm" style={{ marginTop: 4 }}>
                ClearTail checks safety rules before allowing any flight switch or family alert.
              </p>

              <div className="choice-cards">
                {cascade.alternatives.map((alt) => (
                  <div
                    key={alt.flight}
                    className={`choice-card ${alt.cedar_decision === "DENY" ? "risky" : "safe"}`}
                  >
                    <div className="hop-head">
                      <strong>
                        Switch to {alt.flight} ({alt.departure_ist} IST)
                      </strong>
                      <span className={`status-pill ${alt.cedar_decision === "DENY" ? "deny" : "allow"}`}>
                        {alt.cedar_decision === "DENY" ? "Risky (Fog)" : "Safe & Clear"}
                      </span>
                    </div>
                    <p className="muted-xs" style={{ margin: "6px 0 10px" }}>
                      Plane comes from <b>{alt.upstream_origin}</b> · Fare difference: +₹
                      {alt.fare_delta_inr}
                    </p>
                    <button
                      type="button"
                      className={alt.cedar_decision === "DENY" ? "btn-secondary" : "btn-primary"}
                      disabled={busy}
                      onClick={() => {
                        setSelectedAlt(alt.flight);
                        void handleGate2Decision("switch", alt.flight);
                      }}
                    >
                      {alt.cedar_decision === "DENY"
                        ? `Test Blocked Switch (${alt.flight})`
                        : `Switch to Safe Flight (${alt.flight})`}
                    </button>
                  </div>
                ))}
              </div>

              <div className="action-bar" style={{ marginTop: 14 }}>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={busy}
                  onClick={() => void handleGate2Decision("keep")}
                >
                  Keep My Current Flight
                </button>
                <button
                  type="button"
                  className="btn-accent"
                  disabled={busy}
                  onClick={() => void handleGate2Decision("notify_family")}
                >
                  Alert Family Picking Me Up
                </button>
              </div>
            </div>
          )}

          {hold && terminal && (
            <div
              className={`panel-card ${
                hold.status === "BLOCKED_BY_CEDAR" ? "border-deny" : "border-allow"
              }`}
            >
              <h3>
                {hold.status === "BLOCKED_BY_CEDAR"
                  ? "Safety Rule Blocked This Action"
                  : hold.status === "GREEN_LIGHT_TO_LEAVE"
                    ? "Green Light — Safe to Leave for the Airport!"
                    : hold.status === "TIMED_OUT_SAFE_REMINDER"
                      ? "Timed Out — Safe Reminder Sent"
                      : "Confirmed & Notification Sent"}
              </h3>
              <p className="muted-sm" style={{ marginTop: 6 }}>
                {hold.cedar_result?.reason ||
                  hold.timeline[hold.timeline.length - 1]?.detail}
              </p>
              <button
                type="button"
                className="btn-secondary"
                style={{ marginTop: 10 }}
                onClick={() => void handleStart()}
              >
                Start Another Watch
              </button>
            </div>
          )}

          {/* Friendly Voice Message Card */}
          <div className="panel-card">
            <div className="panel-head-row">
              <div>
                <h3>Send Voice Update to Family</h3>
                <p className="muted-xs">
                  Bilingual voice alert in Hindi or Indian English (Amazon Polly · Kajal).
                </p>
              </div>
              <div className="mode-switch">
                {(["hi-IN", "en-IN"] as VoiceLang[]).map((lang) => (
                  <button
                    key={lang}
                    type="button"
                    className={voiceLang === lang ? "mode-btn active" : "mode-btn"}
                    onClick={() => setVoiceLang(lang)}
                  >
                    {lang === "hi-IN" ? "हिन्दी" : "English"}
                  </button>
                ))}
              </div>
            </div>

            <p className="voice-preview" style={{ marginTop: 10 }}>
              {defaultVoiceText}
            </p>

            <div className="action-bar">
              <button
                type="button"
                className="btn-primary"
                onClick={handlePlayVoice}
                disabled={voiceLoading}
              >
                {voiceLoading ? "Preparing audio..." : "🔊 Play Family Voice Alert"}
              </button>
              {voiceNote && <span className="muted-xs">{voiceNote}</span>}
            </div>

            {voiceResult?.audio_url && (
              <audio controls src={voiceResult.audio_url} style={{ width: "100%", marginTop: 10 }} />
            )}
          </div>
        </div>

        {/* Right 5 columns: Clean Activity Summary + Collapsible Technical Details */}
        <div className="col-5 stack-col">
          <div className="panel-card">
            <h3>Live Activity Log</h3>
            {hold ? (
              <ul className="timeline" style={{ marginTop: 12 }}>
                {hold.timeline.map((ev, idx) => (
                  <li key={`${ev.at}-${idx}`}>
                    <div className="tl-head">
                      <strong>{ev.state.replace(/_/g, " ")}</strong>
                      <span className="muted-xs">{new Date(ev.at).toLocaleTimeString()}</span>
                    </div>
                    <div className="muted-sm">{ev.detail}</div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted-sm" style={{ marginTop: 8 }}>
                Activity updates will appear here once you start watching a flight.
              </p>
            )}
          </div>

          <details className="panel-card">
            <summary className="details-summary">
              Developer &amp; Judge Controls (AWS Step Functions &amp; Cedar Rules)
            </summary>
            <div style={{ marginTop: 12 }}>
              <div className="kv-list" style={{ marginBottom: 12 }}>
                <div>
                  <span>Backend Mode</span>
                  <code>{getApiBase() ? "Live AWS Step Functions" : "Local Simulation"}</code>
                </div>
                {hold && (
                  <div>
                    <span>Hold ID</span>
                    <code>{hold.hold_id}</code>
                  </div>
                )}
              </div>

              <div className="form-grid">
                <label className="field">
                  <span>Max Budget (INR)</span>
                  <input
                    type="number"
                    value={maxBudgetInr}
                    onChange={(e) => setMaxBudgetInr(Number(e.target.value) || 0)}
                  />
                </label>
                <label className="field">
                  <span>Local Hour IST (&lt;7 Quiet)</span>
                  <input
                    type="number"
                    min={0}
                    max={23}
                    value={localHourIst}
                    onChange={(e) => setLocalHourIst(Number(e.target.value) || 0)}
                  />
                </label>
                <label className="field">
                  <span>Weather Age (min, &gt;90 blocks)</span>
                  <input
                    type="number"
                    min={0}
                    max={240}
                    value={metarAgeMin}
                    onChange={(e) => setMetarAgeMin(Number(e.target.value) || 0)}
                  />
                </label>
              </div>

              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={familyConsent}
                  onChange={(e) => setFamilyConsent(e.target.checked)}
                />
                <span>Family alert consent enabled (Policy 4)</span>
              </label>
            </div>
          </details>
        </div>
      </div>
    </div>
  );
}

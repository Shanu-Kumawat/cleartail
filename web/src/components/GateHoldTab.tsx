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
import { BoltIcon, ShieldAlertIcon, ShieldCheckIcon, VolumeIcon } from "./Icons";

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
  const [audioPlaying, setAudioPlaying] = useState(false);

  const pollTimerRef = useRef<number | null>(null);

  const upstreamAirport = cascade.hops[0]?.airport ?? "VIDP";
  const upstreamCity = cascade.hops[0]?.city ?? "Delhi";
  const upstreamRvr = cascade.hops[0]?.rvr_m ?? 150;

  useEffect(() => {
    const cleanDefault =
      cascade.alternatives.find((a) => a.cedar_decision === "ALLOW")?.flight ??
      cascade.alternatives[0]?.flight ??
      "QP-1402";
    setSelectedAlt(cleanDefault);
  }, [cascade.flight, cascade.alternatives]);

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
          projected_delay_min: Math.max(cascade.projected_delay_min, 136),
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
          utter.onstart = () => setAudioPlaying(true);
          utter.onend = () => setAudioPlaying(false);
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
            Durable AWS Step Functions <code className="mono">ClearTail-GateHold</code> watches{" "}
            {upstreamCity}&apos;s fog for <b>{cascade.flight}</b> at zero idle compute cost.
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
            <BoltIcon size={15} />
            <span>Quick Demo (Jump to Gate 2)</span>
          </button>
        </div>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {/* Connected 3-Stage Step Functions Pipeline */}
      <div className="steps-3">
        <div className={`sfn-step ${hold?.awaiting_gate1_data ? "active" : step1Done ? "done" : ""}`}>
          <span className="sfn-num mono">01</span>
          <div className="sfn-step-body">
            <div className="sfn-step-top">
              <strong>Gate 1: {upstreamCity} Weather</strong>
              {hold?.awaiting_gate1_data && <span className="pulse-chip">PAUSED · $0 IDLE</span>}
            </div>
            <div className="muted-xs">
              {!hold
                ? "Click Start Watching above"
                : hold.awaiting_gate1_data
                  ? `Waiting for ${upstreamCity} visibility recovery`
                  : `Released: +${hold.projected_delay_min ?? cascade.projected_delay_min} min delay`}
            </div>
          </div>
        </div>

        <div className={`sfn-step ${step2Active ? "active" : terminal ? "done" : ""}`}>
          <span className="sfn-num mono">02</span>
          <div className="sfn-step-body">
            <div className="sfn-step-top">
              <strong>Gate 2: Traveler Decision</strong>
              {step2Active && <span className="pulse-chip">YOUR TAP</span>}
            </div>
            <div className="muted-xs">
              {step2Active
                ? "Choose a safe option below"
                : hold?.status === "GREEN_LIGHT_TO_LEAVE"
                  ? "Delay is small, head to airport"
                  : terminal
                    ? "Decision recorded"
                    : "Activates if delay > 90 min"}
            </div>
          </div>
        </div>

        <div
          className={`sfn-step ${
            hold?.status === "BLOCKED_BY_CEDAR" ? "deny" : terminal ? "allow" : ""
          }`}
        >
          <span className="sfn-num mono">03</span>
          <div className="sfn-step-body">
            <div className="sfn-step-top">
              <strong>Cedar Safety Check</strong>
            </div>
            <div className="muted-xs">
              {hold?.status === "BLOCKED_BY_CEDAR"
                ? "Blocked by fail-closed Cedar rule"
                : hold?.status === "ACTION_APPROVED_AND_NOTIFIED"
                  ? "Approved & alerts dispatched"
                  : hold?.status === "GREEN_LIGHT_TO_LEAVE"
                    ? "Green light notification sent"
                    : "Awaiting decision"}
            </div>
          </div>
        </div>
      </div>

      {/* Main Interactive Workspace */}
      <div className="grid-12">
        <div className="col-7 stack-col">
          {!hold && (
            <div className="panel-card">
              <h3>Ready to Watch {cascade.flight}</h3>
              <p className="muted-sm" style={{ marginTop: 8 }}>
                Click <b>Start Watching</b> to launch a live Step Functions execution paused at Gate 1
                until {upstreamCity} clears, or click <b>Quick Demo</b> to advance directly to the
                Cedar-guarded rebooking choices.
              </p>
            </div>
          )}

          {hold?.awaiting_gate1_data && (
            <div className="panel-card">
              <div className="panel-head-row">
                <h3>Gate 1: Waiting for {upstreamCity} Weather Update</h3>
                <span className="status-pill warn">waitForTaskToken</span>
              </div>
              <p className="muted-sm" style={{ marginTop: 8 }}>
                In production, Step Functions stays paused at zero compute cost until live NOAA METAR
                confirms recovery. Simulate the next weather update below:
              </p>
              <div className="action-bar" style={{ marginTop: 14 }}>
                <button
                  type="button"
                  className="btn-danger"
                  disabled={busy}
                  onClick={() =>
                    handleGate1Release(Math.max(cascade.projected_delay_min, 136), upstreamRvr)
                  }
                >
                  Fog Still Heavy (+{Math.max(cascade.projected_delay_min, 136)}m Delay)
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
              <div className="panel-head-row">
                <h3>
                  Gate 2: Delay is +{hold.projected_delay_min ?? 136} min
                </h3>
                <span className="status-pill warn">Human Confirmation Required</span>
              </div>
              <p className="muted-sm" style={{ marginTop: 6 }}>
                Amazon Verified Permissions evaluates all 10 Cedar policies before any flight switch or
                family pickup alert is approved.
              </p>

              <div className="choice-cards">
                {cascade.alternatives.map((alt) => {
                  const blocked = alt.cedar_decision === "DENY";
                  return (
                    <div
                      key={alt.flight}
                      className={`choice-card ${blocked ? "risky" : "safe"}`}
                    >
                      <div className="hop-head">
                        <strong className="mono">
                          {alt.flight} · {alt.departure_ist} IST
                        </strong>
                        <span className={`cedar-verdict-pill ${blocked ? "deny" : "allow"}`}>
                          {blocked ? <ShieldAlertIcon size={12} /> : <ShieldCheckIcon size={12} />}
                          <span>{blocked ? "Fog Risk" : "Safe & Clear"}</span>
                        </span>
                      </div>
                      <p className="muted-xs" style={{ margin: "8px 0 12px" }}>
                        Origin <b className="mono">{alt.upstream_origin}</b> · Fare difference{" "}
                        <b className="mono">+₹{alt.fare_delta_inr.toLocaleString("en-IN")}</b>
                      </p>
                      <button
                        type="button"
                        className={blocked ? "btn-secondary" : "btn-primary"}
                        disabled={busy}
                        onClick={() => {
                          setSelectedAlt(alt.flight);
                          void handleGate2Decision("switch", alt.flight);
                        }}
                      >
                        {blocked
                          ? `Test Cedar Block (${alt.flight})`
                          : `Switch to Safe Flight (${alt.flight})`}
                      </button>
                    </div>
                  );
                })}
              </div>

              <div className="action-bar" style={{ marginTop: 16 }}>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={busy}
                  onClick={() => void handleGate2Decision("keep")}
                >
                  Keep Current Flight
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
              className={`panel-card terminal-verdict ${
                hold.status === "BLOCKED_BY_CEDAR" ? "deny" : "allow"
              }`}
            >
              <div className="panel-head-row">
                <h3>
                  {hold.status === "BLOCKED_BY_CEDAR"
                    ? "Cedar Policy Blocked This Action"
                    : hold.status === "GREEN_LIGHT_TO_LEAVE"
                      ? "Green Light: Safe to Leave for the Airport"
                      : hold.status === "TIMED_OUT_SAFE_REMINDER"
                        ? "Timed Out: Safe Reminder Sent"
                        : "Approved & Notification Sent"}
                </h3>
                {hold.cedar_result && (
                  <code className="cedar-policy-chip">{hold.cedar_result.policy_id}</code>
                )}
              </div>
              <p className="muted-sm" style={{ marginTop: 8 }}>
                {hold.cedar_result?.reason ||
                  hold.timeline[hold.timeline.length - 1]?.detail}
              </p>
              <button
                type="button"
                className="btn-secondary"
                style={{ marginTop: 12 }}
                onClick={() => void handleStart()}
              >
                Start Another Watch
              </button>
            </div>
          )}

          {/* Amazon Polly Kajal Voice Deck */}
          <div className="panel-card voice-deck">
            <div className="panel-head-row">
              <div>
                <h3>Family Voice Alert · Amazon Polly</h3>
                <p className="muted-xs">
                  Bilingual neural voice (<span className="mono">Kajal</span>) cached in private S3 for
                  instant replay.
                </p>
              </div>
              <div className="mode-switch" role="group" aria-label="Voice language">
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

            <div className="voice-preview-box">
              <div className={`voice-wave ${audioPlaying || voiceLoading ? "playing" : ""}`} aria-hidden="true">
                <span />
                <span />
                <span />
                <span />
                <span />
              </div>
              <p className="voice-preview-text">{defaultVoiceText}</p>
            </div>

            <div className="action-bar" style={{ marginTop: 14 }}>
              <button
                type="button"
                className="btn-primary"
                onClick={handlePlayVoice}
                disabled={voiceLoading}
              >
                <VolumeIcon size={16} />
                <span>{voiceLoading ? "Synthesizing audio..." : "Play Family Voice Alert"}</span>
              </button>
              {voiceResult && (
                <span className="tag subtle mono">
                  {voiceResult.cache_hit ? "S3 CACHE HIT · ₹0.04" : "POLLY LIVE · ₹0.20"}
                </span>
              )}
              {voiceNote && <span className="muted-xs">{voiceNote}</span>}
            </div>

            {voiceResult?.audio_url && (
              <audio
                controls
                src={voiceResult.audio_url}
                onPlay={() => setAudioPlaying(true)}
                onPause={() => setAudioPlaying(false)}
                onEnded={() => setAudioPlaying(false)}
                className="voice-audio-player"
              />
            )}
          </div>
        </div>

        {/* Right 5 columns: Activity Rail + Collapsible Judge Controls */}
        <div className="col-5 stack-col">
          <div className="panel-card">
            <div className="panel-head-row">
              <h3>Step Functions Timeline</h3>
              {hold && <code className="mono">{hold.hold_id}</code>}
            </div>
            {hold ? (
              <ul className="timeline" style={{ marginTop: 14 }}>
                {hold.timeline.map((ev, idx) => (
                  <li key={`${ev.at}-${idx}`}>
                    <div className="tl-head">
                      <strong>{ev.state.replace(/_/g, " ")}</strong>
                      <span className="muted-xs mono">{new Date(ev.at).toLocaleTimeString()}</span>
                    </div>
                    <div className="muted-sm">{ev.detail}</div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted-sm" style={{ marginTop: 10 }}>
                State transitions, task tokens, and Cedar audit confirmations will appear here once a
                watch starts.
              </p>
            )}
          </div>

          <details className="panel-card">
            <summary className="details-summary">
              Developer &amp; Judge Controls (Step Functions &amp; Cedar Rules)
            </summary>
            <div style={{ marginTop: 14 }}>
              <div className="kv-list" style={{ marginBottom: 14 }}>
                <div>
                  <span>Backend Engine</span>
                  <code className="mono">
                    {getApiBase() ? "Live AWS Step Functions" : "Local Simulation"}
                  </code>
                </div>
                {hold && (
                  <div>
                    <span>Execution Hold ID</span>
                    <code className="mono">{hold.hold_id}</code>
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
                  <span>METAR Age (min, &gt;90 blocks)</span>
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

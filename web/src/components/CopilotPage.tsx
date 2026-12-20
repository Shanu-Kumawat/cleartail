import { useState } from "react";
import { askCopilot } from "../api/cleartailClient";
import type { CascadeResponse, CopilotLang, CopilotMessage } from "../types/cleartail";
import { SendIcon, ShieldAlertIcon, ShieldCheckIcon } from "./Icons";

interface CopilotPageProps {
  cascade: CascadeResponse;
}

export function CopilotPage({ cascade }: CopilotPageProps) {
  const [lang, setLang] = useState<CopilotLang>("en");
  const [input, setInput] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<CopilotMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      lang: "en",
      text: `Hi! Ask me why ${cascade.flight} is delayed or which backup flight is safe to book (in English or हिन्दी). Every number is verified against the deterministic engine before it reaches you.`,
      provenance: "ENGINE_VERIFIED",
      cedar_badge: "INFO",
    },
  ]);

  const sendPrompt = async (promptText: string) => {
    const trimmed = promptText.trim();
    if (!trimmed || loading) return;

    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: "user", lang, text: trimmed },
    ]);
    setInput("");
    setLoading(true);
    try {
      const reply = await askCopilot({ query: trimmed, lang, cascade });
      setMessages((prev) => [...prev, reply]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Travel Helper · English &amp; हिन्दी</h1>
          <p className="muted-sm">
            Amazon Bedrock Mantle phrases clear answers from live METAR &amp; queue facts; a strict
            numeric verifier blocks any ungrounded figure.
          </p>
        </div>
        <div className="mode-switch" role="group" aria-label="Assistant language">
          <button
            type="button"
            className={lang === "en" ? "mode-btn active" : "mode-btn"}
            onClick={() => setLang("en")}
          >
            English
          </button>
          <button
            type="button"
            className={lang === "hi" ? "mode-btn active" : "mode-btn"}
            onClick={() => setLang("hi")}
          >
            हिन्दी (Hindi)
          </button>
        </div>
      </div>

      <div className="grid-12">
        <div className="col-7 panel-card chat-panel">
          <div className="quick-prompts">
            <button
              type="button"
              className="btn-chip"
              onClick={() =>
                void sendPrompt(
                  lang === "hi"
                    ? `${cascade.flight} लेट क्यों है?`
                    : `Why is ${cascade.flight} delayed if Bangalore is sunny?`
                )
              }
            >
              {lang === "hi" ? "यह फ़्लाइट लेट क्यों है?" : "Why is my flight delayed?"}
            </button>
            <button
              type="button"
              className="btn-chip"
              onClick={() =>
                void sendPrompt(
                  lang === "hi"
                    ? "दूसरी सुरक्षित फ़्लाइट कौन सी है?"
                    : "Which alternative flight is safe to switch to?"
                )
              }
            >
              {lang === "hi" ? "सुरक्षित विकल्प कौन सा है?" : "Which backup flight is safe?"}
            </button>
            <button
              type="button"
              className="btn-chip"
              onClick={() =>
                void sendPrompt(
                  lang === "hi"
                    ? "कोहरा कब तक छंटेगा?"
                    : "When should the upstream fog lift?"
                )
              }
            >
              {lang === "hi" ? "कोहरा कब तक छंटेगा?" : "When will the fog lift?"}
            </button>
          </div>

          <div className="chat-log tall">
            {messages.map((m) => (
              <div key={m.id} className={`chat-msg ${m.role}`}>
                <div className="chat-meta">
                  <strong>{m.role === "user" ? "You" : "ClearTail Co-Pilot"}</strong>
                  {m.provenance && <span className="tag subtle mono">{m.provenance}</span>}
                </div>
                <div className="chat-body">{m.text}</div>
                {m.verified_numbers && m.verified_numbers.length > 0 && (
                  <div className="verified-row">
                    <span>Verified facts:</span>
                    {m.verified_numbers.map((n) => (
                      <code key={n} className="mono">{n}</code>
                    ))}
                  </div>
                )}
              </div>
            ))}

            {loading && (
              <div className="chat-msg assistant typing-msg" aria-live="polite">
                <div className="chat-meta">
                  <strong>ClearTail Co-Pilot</strong>
                  <span className="tag subtle mono">VERIFYING FACTS</span>
                </div>
                <div className="typing-shimmer" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </div>
              </div>
            )}
          </div>

          <form
            className="chat-form"
            onSubmit={(e) => {
              e.preventDefault();
              void sendPrompt(input);
            }}
          >
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                lang === "hi"
                  ? "हिन्दी या अंग्रेज़ी में अपना सवाल लिखें..."
                  : "Ask about your delay, fog lift time, or safe backups..."
              }
            />
            <button type="submit" className="btn-primary" disabled={loading || !input.trim()}>
              <SendIcon size={15} />
              <span>{loading ? "Replying..." : "Send"}</span>
            </button>
          </form>
        </div>

        <div className="col-5 stack-col">
          <div className="panel-card">
            <h3>Cedar Alternative Screening</h3>
            <p className="muted-xs" style={{ marginTop: 4 }}>
              Every backup flight is screened against upstream visibility before recommendation.
            </p>
            <div className="alts-stack" style={{ marginTop: 14 }}>
              {cascade.alternatives.map((alt) => {
                const blocked = alt.cedar_decision === "DENY";
                return (
                  <div
                    key={alt.flight}
                    className={`boarding-alt ${blocked ? "deny" : "allow"}`}
                  >
                    <div className="boarding-alt-head">
                      <strong className="mono">
                        {alt.flight} · {alt.departure_ist} IST
                      </strong>
                      <span className={`cedar-verdict-pill ${blocked ? "deny" : "allow"}`}>
                        {blocked ? <ShieldAlertIcon size={12} /> : <ShieldCheckIcon size={12} />}
                        <span>{blocked ? "Cedar Blocked" : "Safe to Book"}</span>
                      </span>
                    </div>
                    <div className="hop-meta">
                      Origin <b className="mono">{alt.upstream_origin}</b> · Extra fare{" "}
                      <b className="mono">+₹{alt.fare_delta_inr.toLocaleString("en-IN")}</b>
                    </div>
                    <div className="muted-sm">{alt.cedar_reason}</div>
                  </div>
                );
              })}
            </div>
          </div>

          <details className="panel-card" open>
            <summary className="details-summary">6 Fail-Closed Safety Rules (AWS Cedar)</summary>
            <ul className="policy-list" style={{ marginTop: 12 }}>
              <li>
                <strong>1. No Foggy Backups</strong>
                <span className="muted-xs">Never suggests a backup flight whose plane originates at a foggy hub.</span>
              </li>
              <li>
                <strong>2. Respects Budget</strong>
                <span className="muted-xs">Blocks expensive switches above your fare ceiling.</span>
              </li>
              <li>
                <strong>3. Explicit Confirmation</strong>
                <span className="muted-xs">Never rebooks a ticket without your direct confirmation tap.</span>
              </li>
              <li>
                <strong>4. Family Permission</strong>
                <span className="muted-xs">Only alerts pickup contacts when opt-in consent is active.</span>
              </li>
              <li>
                <strong>5. Quiet Hours</strong>
                <span className="muted-xs">Respects pre-07:00 IST quiet hours unless delay exceeds 2 hours.</span>
              </li>
              <li>
                <strong>6. Fresh Weather Only</strong>
                <span className="muted-xs">Refuses switch advice if upstream METAR data is older than 90 min.</span>
              </li>
            </ul>
          </details>
        </div>
      </div>
    </div>
  );
}

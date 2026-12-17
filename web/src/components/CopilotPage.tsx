import { useState } from "react";
import { askCopilot } from "../api/cleartailClient";
import type { CascadeResponse, CopilotLang, CopilotMessage } from "../types/cleartail";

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
      text: `Hi! Ask me why ${cascade.flight} is delayed or which alternative flight is safe to book (in English or हिन्दी).`,
      provenance: "Verified with flight engine",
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
          <h1>Travel Assistant (English &amp; हिन्दी)</h1>
          <p className="muted-sm">
            Get clear answers grounded in real weather numbers, plus safe alternative flights.
          </p>
        </div>
        <div className="mode-switch">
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
          </div>

          <div className="chat-log tall">
            {messages.map((m) => (
              <div key={m.id} className={`chat-msg ${m.role}`}>
                <div className="chat-meta">
                  <strong>{m.role === "user" ? "You" : "ClearTail Assistant"}</strong>
                  {m.provenance && <span className="tag subtle">{m.provenance}</span>}
                </div>
                <div>{m.text}</div>
                {m.verified_numbers && m.verified_numbers.length > 0 && (
                  <div className="verified-row">
                    Checked facts:{" "}
                    {m.verified_numbers.map((n) => (
                      <code key={n}>{n}</code>
                    ))}
                  </div>
                )}
              </div>
            ))}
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
                  : "Ask about your delay or alternative flights..."
              }
            />
            <button type="submit" className="btn-primary" disabled={loading || !input.trim()}>
              {loading ? "Replying..." : "Send"}
            </button>
          </form>
        </div>

        <div className="col-5 stack-col">
          <div className="panel-card">
            <h3>Alternative Flight Safety Check</h3>
            <p className="muted-xs" style={{ marginTop: 4 }}>
              We check where each backup airplane is coming from before recommending it.
            </p>
            <div className="alts" style={{ marginTop: 12 }}>
              {cascade.alternatives.map((alt) => (
                <div
                  key={alt.flight}
                  className={`alt-card ${alt.cedar_decision === "DENY" ? "deny" : "allow"}`}
                >
                  <div className="hop-head">
                    <strong>
                      {alt.flight} · {alt.departure_ist} IST
                    </strong>
                    <span className={`status-pill ${alt.cedar_decision === "DENY" ? "deny" : "allow"}`}>
                      {alt.cedar_decision === "DENY" ? "Blocked (Fog)" : "Safe to Book"}
                    </span>
                  </div>
                  <div className="hop-meta">
                    Origin: <b>{alt.upstream_origin}</b> · Extra fare: +₹{alt.fare_delta_inr}
                  </div>
                  <div className="muted-sm">{alt.cedar_reason}</div>
                </div>
              ))}
            </div>
          </div>

          <details className="panel-card">
            <summary className="details-summary">View 6 Automatic Safety Rules (Cedar)</summary>
            <ul className="policy-list" style={{ marginTop: 10 }}>
              <li>
                <strong>1. No Foggy Backups</strong>
                <span className="muted-xs">Never suggests a backup flight whose plane is coming from a foggy airport.</span>
              </li>
              <li>
                <strong>2. Respects Budget</strong>
                <span className="muted-xs">Blocks expensive switches above your price limit.</span>
              </li>
              <li>
                <strong>3. You Stay in Control</strong>
                <span className="muted-xs">Never rebooks your ticket without your explicit tap.</span>
              </li>
              <li>
                <strong>4. Family Permission</strong>
                <span className="muted-xs">Only alerts pickup contacts if you opt in.</span>
              </li>
              <li>
                <strong>5. Quiet Hours</strong>
                <span className="muted-xs">Won&apos;t wake family before 7 AM unless delay exceeds 2 hours.</span>
              </li>
              <li>
                <strong>6. Fresh Weather Only</strong>
                <span className="muted-xs">Refuses switch advice if weather data is older than 90 minutes.</span>
              </li>
            </ul>
          </details>
        </div>
      </div>
    </div>
  );
}

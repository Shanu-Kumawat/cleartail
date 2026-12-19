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
      text: `ask why ${cascade.flight} is delayed, or which alternative is safe. answers are grounded in the deterministic cascade numbers.`,
      provenance: "verified cascade facts",
      cedar_badge: "INFO",
    },
  ]);

  const sendPrompt = async (promptText: string) => {
    const trimmed = promptText.trim();
    if (!trimmed || loading) return;

    setMessages((previous) => [
      ...previous,
      { id: `u-${Date.now()}`, role: "user", lang, text: trimmed },
    ]);
    setInput("");
    setLoading(true);
    try {
      const reply = await askCopilot({ query: trimmed, lang, cascade });
      setMessages((previous) => [...previous, reply]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="page-stack copilot-page">
      <div className="page-header">
        <div>
          <h1>verified travel copilot</h1>
          <p className="muted-sm">
            english and हिन्दी answers. the model explains; the python engine owns every number.
          </p>
        </div>
        <div className="mode-switch">
          <button
            type="button"
            className={lang === "en" ? "mode-btn active" : "mode-btn"}
            onClick={() => setLang("en")}
          >
            english
          </button>
          <button
            type="button"
            className={lang === "hi" ? "mode-btn active" : "mode-btn"}
            onClick={() => setLang("hi")}
          >
            हिन्दी
          </button>
        </div>
      </div>

      <div className="copilot-layout">
        <section className="copilot-console" aria-label="verified travel assistant">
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
              why delayed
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
              safe alternative
            </button>
          </div>

          <div className="chat-log tall transcript-log">
            {messages.map((message) => (
              <article key={message.id} className={`chat-msg ${message.role}`}>
                <div className="chat-meta">
                  <strong>{message.role === "user" ? "you" : "cleartail"}</strong>
                  {message.provenance && <span className="tag subtle">{message.provenance}</span>}
                </div>
                <p>{message.text}</p>
                {message.verified_numbers && message.verified_numbers.length > 0 && (
                  <div className="verified-row">
                    checked facts:
                    {message.verified_numbers.map((number) => (
                      <code key={number}>{number}</code>
                    ))}
                  </div>
                )}
              </article>
            ))}
          </div>

          <form
            className="chat-form"
            onSubmit={(event) => {
              event.preventDefault();
              void sendPrompt(input);
            }}
          >
            <input
              type="text"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder={
                lang === "hi"
                  ? "हिन्दी या अंग्रेज़ी में अपना सवाल लिखें"
                  : "ask about the delay or safe alternatives"
              }
            />
            <button type="submit" className="btn-primary" disabled={loading || !input.trim()}>
              {loading ? "replying" : "send"}
            </button>
          </form>
        </section>

        <aside className="copilot-evidence" aria-label="alternative flight safety evidence">
          <div className="evidence-heading">
            <h2>alternatives ledger</h2>
            <span className="muted-xs">origin weather checked before advice</span>
          </div>
          <div className="alternative-ledger">
            {cascade.alternatives.map((alternative) => (
              <div key={alternative.flight} className={`alternative-row ${alternative.cedar_decision === "DENY" ? "deny" : "allow"}`}>
                <div className="alternative-main">
                  <strong>{alternative.flight}</strong>
                  <span>{alternative.departure_ist} IST · from {alternative.upstream_origin}</span>
                </div>
                <div className="alternative-fare">+₹{alternative.fare_delta_inr}</div>
                <span className={`status-pill ${alternative.cedar_decision === "DENY" ? "deny" : "allow"}`}>
                  {alternative.cedar_decision === "DENY" ? "blocked" : "safe"}
                </span>
                <p>{alternative.cedar_reason}</p>
              </div>
            ))}
          </div>

          <details className="cedar-rules-details">
            <summary>cedar guardrails</summary>
            <ol>
              <li>never recommend a backup aircraft arriving from an lvp airport.</li>
              <li>respect the traveler&apos;s fare ceiling.</li>
              <li>never rebook without an explicit human choice.</li>
              <li>only alert pickup contacts after consent.</li>
              <li>respect quiet hours unless the delay is severe.</li>
              <li>refuse advice when weather evidence is stale.</li>
            </ol>
          </details>
        </aside>
      </div>
    </div>
  );
}

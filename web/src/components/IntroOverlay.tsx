import { useEffect, useState } from "react";

const INTRO_KEY = "cleartail-intro-seen";

/**
 * First-run cinematic: what cleartail is, in three lines, then dissolve into
 * the living globe. The globe is already rendering underneath — the overlay
 * fades rather than cuts so the planet feels continuous.
 */
export function IntroOverlay() {
  const [visible, setVisible] = useState(() => {
    try {
      return !window.sessionStorage.getItem(INTRO_KEY);
    } catch {
      return true;
    }
  });
  const [fading, setFading] = useState(false);

  useEffect(() => {
    if (!visible) return;
    const auto = window.setTimeout(() => dismiss(), 9000);
    return () => window.clearTimeout(auto);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);

  if (!visible) return null;

  const dismiss = () => {
    setFading(true);
    try {
      window.sessionStorage.setItem(INTRO_KEY, "1");
    } catch {
      /* storage unavailable — overlay simply reappears next load */
    }
    window.setTimeout(() => setVisible(false), 900);
    window.dispatchEvent(new CustomEvent("cleartail:enter"));
  };

  return (
    <div
      className={`intro-overlay${fading ? " fading" : ""}`}
      role="dialog"
      aria-label="What ClearTail is"
      onClick={dismiss}
    >
      <div className="intro-card">
        <p className="intro-kicker">cleartail</p>
        <h1>your aircraft's day,<br />not your flight's status.</h1>
        <p className="intro-body">
          the plane flying you this afternoon has been flying since dawn.
          when fog closes delhi at first light, the queue it joins travels
          with the airframe all day — hop after hop. this is that cascade,
          reconstructed from real weather and real observed aircraft movement.
        </p>
        <p className="intro-hint">
          type your flight in the panel — hover any airport — click a plane to ride its cockpit
        </p>
        <button type="button" className="intro-enter" onClick={dismiss}>
          enter
        </button>
      </div>
    </div>
  );
}

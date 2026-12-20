import type { CascadeResponse } from "../types/cleartail";
import { ChevronDownIcon } from "./Icons";

const HERO_VIDEO_URL =
  "https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260328_091828_e240eb17-6edc-4129-ad9d-98678e3fd238.mp4";

interface HeroSectionProps {
  cascade: CascadeResponse;
  onDiscoverRadar: () => void;
  onStartWatch: () => void;
}

export function HeroSection({
  cascade,
  onDiscoverRadar,
  onStartWatch,
}: HeroSectionProps) {
  const isHold = cascade.recommendation === "HOLD_AT_HOME";
  const delayHrs = Math.floor(cascade.projected_delay_min / 60);
  const delayRem = cascade.projected_delay_min % 60;
  const delayText = delayHrs > 0 ? `${delayHrs} hr ${delayRem} min` : `${delayRem} min`;

  return (
    <section className="hero-section">
      <video
        className="hero-video"
        src={HERO_VIDEO_URL}
        autoPlay
        muted
        loop
        playsInline
      />
      <div className="hero-scrim" aria-hidden="true" />
      <div className="hero-bottom-fade" aria-hidden="true" />

      <div className="hero-layer">
        <div className="hero-center">
          <div className="hero-content">
            <p className="hero-eyebrow">SMART FLIGHT DELAY CHECKER</p>

            <h1 className="hero-heading">
              <span className="hero-line-1">Know Early.</span>
              <span className="hero-line-2">Travel Easy.</span>
            </h1>

            <p className="hero-subtitle">
              Airport screens only show local weather. We check where your airplane is coming from,
              {isHold
                ? ` warning you early about ${cascade.flight}'s ${delayText} fog delay so you don't get stuck waiting at the airport.`
                : ` confirming ${cascade.flight} has clear skies along its entire route.`}
            </p>

            <div className="hero-cta-row">
              <button type="button" className="hero-btn-secondary" onClick={onDiscoverRadar}>
                Check My Flight
              </button>
              <button type="button" className="hero-btn-primary" onClick={onStartWatch}>
                Get Delay Alerts
              </button>
            </div>
          </div>
        </div>

        <div className="hero-dock">
          <button
            type="button"
            className="hero-scroll-pill"
            onClick={onDiscoverRadar}
            aria-label="Scroll to live flight cascade radar"
          >
            <span className={`hero-status-dot ${isHold ? "alert" : "clear"}`} />
            <span className="mono">{cascade.flight}</span>
            <span className="hero-scroll-sep" aria-hidden="true" />
            <span>
              {isHold
                ? `Board: On Time · ClearTail: +${delayText}`
                : "Board: On Time · Clear skies upstream"}
            </span>
            <ChevronDownIcon size={15} className="hero-scroll-chevron" />
          </button>
        </div>
      </div>
    </section>
  );
}

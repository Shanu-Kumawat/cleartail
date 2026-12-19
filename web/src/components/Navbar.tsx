import { useState } from "react";
import type { AppRoute, DemoMode, HealthResponse } from "../types/cleartail";
import { BrandMark } from "./Icons";

interface NavbarProps {
  route: AppRoute;
  onNavigate: (route: AppRoute) => void;
  mode: DemoMode;
  onModeChange: (mode: DemoMode) => void;
  health: HealthResponse | null;
  usingLiveApi: boolean;
  onToggleApiTarget: () => void;
}

const NAV_ITEMS: Array<{ route: AppRoute; label: string }> = [
  { route: "/radar", label: "Flight Check" },
  { route: "/airports", label: "City Weather" },
  { route: "/gatehold", label: "Flight Alerts" },
  { route: "/copilot", label: "Ask Helper" },
  { route: "/audit", label: "Safety Log" },
  { route: "/endpoints", label: "API" },
];

export function Navbar({
  route,
  onNavigate,
  mode,
  onModeChange,
  health,
  usingLiveApi,
  onToggleApiTarget,
}: NavbarProps) {
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleNavClick = (target: AppRoute) => {
    onNavigate(target);
    setMobileOpen(false);
  };

  return (
    <header className="nav-shell nav-fixed">
      <div className="nav-container">
        <a
          href="#/radar"
          className="nav-brand"
          onClick={(e) => {
            e.preventDefault();
            handleNavClick("/radar");
          }}
        >
          <BrandMark size={28} className="nav-brand-mark" />
          <span>ClearTail</span>
        </a>

        <nav className="nav-desktop" aria-label="Primary navigation">
          {NAV_ITEMS.map((item) => (
            <a
              key={item.route}
              href={`#${item.route}`}
              className={`nav-item ${route === item.route ? "active" : ""}`}
              onClick={(e) => {
                e.preventDefault();
                handleNavClick(item.route);
              }}
            >
              {item.label}
            </a>
          ))}
        </nav>

        <div className="nav-right-desktop">
          <div className="mode-pill-group" role="group" aria-label="Weather scenario">
            {(["delhi_meltdown", "live", "clear_morning"] as DemoMode[]).map((m) => (
              <button
                key={m}
                type="button"
                className={`mode-pill-btn ${mode === m ? "active" : ""}`}
                onClick={() => onModeChange(m)}
              >
                {m === "delhi_meltdown" ? "Fog Day" : m === "live" ? "Live" : "Clear Day"}
              </button>
            ))}
          </div>

          <button
            type="button"
            className={`conn-pill ${usingLiveApi ? "live" : ""}`}
            onClick={onToggleApiTarget}
            title="Switch between Live AWS Backend and Offline Sample Data"
          >
            <span className={`conn-dot ${health?.live_endpoint ? "on" : ""}`} />
            <span>{usingLiveApi ? "Live Server" : "Sample Mode"}</span>
          </button>
        </div>

        <button
          type="button"
          className="mobile-toggle"
          onClick={() => setMobileOpen((prev) => !prev)}
          aria-expanded={mobileOpen}
          aria-label={mobileOpen ? "Close menu" : "Open menu"}
        >
          {mobileOpen ? (
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M18 6 6 18" />
              <path d="m6 6 12 12" />
            </svg>
          ) : (
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <line x1="4" x2="20" y1="12" y2="12" />
              <line x1="4" x2="20" y1="6" y2="6" />
              <line x1="4" x2="20" y1="18" y2="18" />
            </svg>
          )}
        </button>
      </div>

      {mobileOpen && (
        <div className="mobile-dropdown">
          <div className="mobile-links">
            {NAV_ITEMS.map((item) => (
              <a
                key={item.route}
                href={`#${item.route}`}
                className={`mobile-link ${route === item.route ? "active" : ""}`}
                onClick={(e) => {
                  e.preventDefault();
                  handleNavClick(item.route);
                }}
              >
                {item.label}
              </a>
            ))}
          </div>

          <div className="mobile-controls">
            <div className="mode-pill-group">
              {(["delhi_meltdown", "live", "clear_morning"] as DemoMode[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  className={`mode-pill-btn ${mode === m ? "active" : ""}`}
                  onClick={() => {
                    onModeChange(m);
                    setMobileOpen(false);
                  }}
                >
                  {m === "delhi_meltdown" ? "Fog Day" : m === "live" ? "Live" : "Clear Day"}
                </button>
              ))}
            </div>
            <button type="button" className={`conn-pill ${usingLiveApi ? "live" : ""}`} onClick={onToggleApiTarget}>
              <span className={`conn-dot ${health?.live_endpoint ? "on" : ""}`} />
              <span>{usingLiveApi ? "Live Server" : "Sample Mode"}</span>
            </button>
          </div>
        </div>
      )}
    </header>
  );
}

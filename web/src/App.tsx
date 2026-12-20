import { useCallback, useEffect, useState } from "react";
import {
  DEPLOYED_AWS_API_URL,
  fetchAirports,
  fetchAuditSummary,
  fetchCascade,
  fetchHealth,
  getApiBase,
  setApiBase,
} from "./api/cleartailClient";
import { AirportsPage } from "./components/AirportsPage";
import { ApiEndpointsPage } from "./components/ApiEndpointsPage";
import { AuditPage } from "./components/AuditPage";
import { AirfieldWorld } from "./components/AirfieldWorld";
import { CopilotPage } from "./components/CopilotPage";
import { GateHoldTab } from "./components/GateHoldTab";
import { HeroSection } from "./components/HeroSection";
import { Navbar } from "./components/Navbar";
import {
  buildMockAirports,
  buildMockCascade,
  MOCK_AUDIT_SUMMARY,
} from "./data/mockFixtures";
import type {
  AirportStatus,
  AppRoute,
  AuditSummaryResponse,
  CascadeResponse,
  DemoMode,
  HealthResponse,
} from "./types/cleartail";

const VALID_ROUTES = new Set<AppRoute>([
  "/radar",
  "/airports",
  "/gatehold",
  "/copilot",
  "/audit",
  "/endpoints",
]);

function normalizePath(raw: string): AppRoute {
  const withoutHash = raw.replace(/^#/, "");
  if (withoutHash === "/" || withoutHash === "") return "/radar";
  const clean = withoutHash.replace(/\/+$/, "") as AppRoute;
  return VALID_ROUTES.has(clean) ? clean : "/radar";
}

function readCurrentRoute(): AppRoute {
  if (window.location.hash && window.location.hash.startsWith("#/")) {
    return normalizePath(window.location.hash);
  }
  return normalizePath(window.location.pathname);
}

export default function App() {
  const [route, setRoute] = useState<AppRoute>(() => readCurrentRoute());
  const [mode, setMode] = useState<DemoMode>("delhi_meltdown");
  const [flight, setFlight] = useState<string>("6E-214");
  const [usingLiveApi, setUsingLiveApi] = useState<boolean>(() => Boolean(getApiBase()));

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [cascade, setCascade] = useState<CascadeResponse>(() =>
    buildMockCascade("6E-214", "delhi_meltdown")
  );
  const [globeSelectedIcao, setGlobeSelectedIcao] = useState(cascade.hops[0]?.airport ?? "VIDP");
  const [airports, setAirports] = useState<AirportStatus[]>(() =>
    buildMockAirports("delhi_meltdown")
  );
  const [airportsFromLive, setAirportsFromLive] = useState(false);
  const [auditSummary, setAuditSummary] = useState<AuditSummaryResponse>(MOCK_AUDIT_SUMMARY);
  const [auditFromLive, setAuditFromLive] = useState(false);

  const [loading, setLoading] = useState(false);
  const [autoGateHoldToken, setAutoGateHoldToken] = useState(0);
  const [activeHoldId, setActiveHoldId] = useState<string | undefined>(undefined);

  const navigate = useCallback((nextRoute: AppRoute) => {
    setRoute(nextRoute);
    const nextHash = `#${nextRoute}`;
    if (window.location.hash !== nextHash) {
      window.history.pushState(null, "", nextHash);
    }
    window.scrollTo({ top: 0, behavior: "instant" as ScrollBehavior });
  }, []);

  // sub-pages share one persistent overlay element, so its scroll position
  // survives navigation — without this reset, opening flight alerts from a
  // half-scrolled city weather ledger lands you mid-page in the wrong ledger.
  // navigation must teleport, never animate.
  useEffect(() => {
    const overlay = document.querySelector(".workspace-overlay");
    if (overlay) overlay.scrollTop = 0;
  }, [route]);

  useEffect(() => {
    const onNavChange = () => setRoute(readCurrentRoute());
    window.addEventListener("popstate", onNavChange);
    window.addEventListener("hashchange", onNavChange);
    return () => {
      window.removeEventListener("popstate", onNavChange);
      window.removeEventListener("hashchange", onNavChange);
    };
  }, []);

  const pingHealth = useCallback(async () => {
    const res = await fetchHealth();
    setHealth(res);
  }, []);

  const refreshRadar = useCallback(async (selectedFlight: string, selectedMode: DemoMode) => {
    setLoading(true);
    try {
      const [cascadeRes, airportsRes] = await Promise.all([
        fetchCascade(selectedFlight, selectedMode),
        fetchAirports(selectedMode),
      ]);
      setCascade(cascadeRes.cascade);
      setAirports(airportsRes.airports);
      setAirportsFromLive(airportsRes.fromLiveApi);
    } finally {
      setLoading(false);
    }
  }, []);

  const refreshAudit = useCallback(async () => {
    const res = await fetchAuditSummary();
    setAuditSummary(res.summary);
    setAuditFromLive(res.fromLiveApi);
  }, []);

  useEffect(() => {
    void pingHealth();
    void refreshRadar(flight, mode);
    void refreshAudit();
  }, [flight, mode, usingLiveApi, pingHealth, refreshRadar, refreshAudit]);

  const handleToggleApiTarget = () => {
    if (usingLiveApi) {
      setApiBase("");
      setUsingLiveApi(false);
    } else {
      setApiBase(DEPLOYED_AWS_API_URL);
      setUsingLiveApi(true);
    }
  };

  const handleOpenGateHold = () => {
    navigate("/gatehold");
    setAutoGateHoldToken((n) => n + 1);
  };

  const handleDiscoverRadar = () => {
    document.getElementById("radar-workspace")?.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <div className="app-shell">
      <Navbar
        route={route}
        onNavigate={navigate}
        mode={mode}
        onModeChange={setMode}
        health={health}
        usingLiveApi={usingLiveApi}
        onToggleApiTarget={handleToggleApiTarget}
      />

      {route === "/radar" && (
        <HeroSection
          cascade={cascade}
          onDiscoverRadar={handleDiscoverRadar}
          onStartWatch={handleOpenGateHold}
        />
      )}

      <main id="radar-workspace" className="world-main">
        <AirfieldWorld
          flight={flight}
          onSelectFlight={setFlight}
          cascade={cascade}
          airports={airports}
          loading={loading}
          onOpenGateHold={handleOpenGateHold}
          onNavigate={navigate}
          selectedIcao={globeSelectedIcao}
          onSelectAirportIcao={setGlobeSelectedIcao}
        />
      </main>

      {route !== "/radar" && (
      <main
        className="workspace workspace-subpage workspace-overlay"
      >
        <div className="overlay-back-row">
          <button
            type="button"
            className="btn-secondary back-button"
            onClick={() => navigate("/radar")}
            aria-label="back to the world theater"
          >
            ← back to the world
          </button>
        </div>
        {route === "/airports" && (
          <AirportsPage
            airports={airports}
            fromLiveApi={airportsFromLive}
            onRefresh={() => void refreshRadar(flight, mode)}
            onWatchAirport={(icao) => {
              setGlobeSelectedIcao(icao);
              navigate("/radar");
            }}
          />
        )}

        {route === "/gatehold" && (
          <GateHoldTab
            cascade={cascade}
            autoTriggerToken={autoGateHoldToken}
            onHoldCreated={setActiveHoldId}
            onAuditChanged={() => void refreshAudit()}
          />
        )}

        {route === "/copilot" && <CopilotPage cascade={cascade} />}

        {route === "/audit" && (
          <AuditPage
            auditSummary={auditSummary}
            auditFromLiveApi={auditFromLive}
            onRefreshAudit={() => void refreshAudit()}
          />
        )}

        {route === "/endpoints" && (
          <ApiEndpointsPage
            activeHoldId={activeHoldId}
            usingLiveApi={usingLiveApi}
            onToggleApiTarget={handleToggleApiTarget}
          />
        )}
      </main>
      )}
    </div>
  );
}

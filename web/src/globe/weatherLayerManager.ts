import * as Cesium from "cesium";
import type { DemoMode } from "../types/cleartail";
import { fetchWeatherGrid, type WeatherGrid } from "./weatherGrid";
import { createWindLayer, weatherGridToWindField, type WindLayerHandle } from "./windRenderer";
import {
  CLOUD_SHELL_HEIGHT_M,
  HUMIDITY_SHELL_HEIGHT_M,
  RAIN_SHELL_HEIGHT_M,
  renderScalarGridToCanvas,
  type ShellKind,
} from "./weatherShell";

export interface WeatherLayerToggles {
  wind: boolean;
  rain: boolean;
  cloud: boolean;
  humidity: boolean;
}

export interface WeatherLayerSession {
  setToggles(toggles: WeatherLayerToggles): void;
  readonly provenanceLabel: string | null;
  readonly ready: Promise<boolean>;
  dispose(): void;
}

function addShellEntity(
  viewer: Cesium.Viewer,
  grid: WeatherGrid,
  kind: ShellKind
): Cesium.Entity {
  const values =
    kind === "rain" ? grid.precipitation : kind === "cloud" ? grid.cloudCover : grid.humidity;
  const canvas = renderScalarGridToCanvas(grid, values, kind);
  const height =
    kind === "rain"
      ? RAIN_SHELL_HEIGHT_M
      : kind === "cloud"
        ? CLOUD_SHELL_HEIGHT_M
        : HUMIDITY_SHELL_HEIGHT_M;
  return viewer.entities.add({
    id: `weather-shell-${kind}`,
    rectangle: {
      coordinates: Cesium.Rectangle.fromDegrees(
        grid.rectangle.west,
        grid.rectangle.south,
        grid.rectangle.east,
        grid.rectangle.north
      ),
      height,
      material: new Cesium.ImageMaterialProperty({
        image: canvas,
        transparent: true,
      }),
      rotation: 0,
      granularity: Cesium.Math.toRadians(0.5),
    },
  });
}

/**
 * Owns every weather primitive for one viewer + mode combination. The grid
 * fetch is asynchronous; toggles applied before it resolves take effect as
 * soon as the data lands. Dispose is idempotent and safe mid-fetch.
 */
export function createWeatherLayerSession(
  viewer: Cesium.Viewer,
  mode: DemoMode,
  initialToggles: WeatherLayerToggles,
  reducedMotion: boolean
): WeatherLayerSession {
  let toggles = { ...initialToggles };
  let disposed = false;
  let grid: WeatherGrid | null = null;
  let provenance: string | null = null;
  let wind: WindLayerHandle | null = null;
  const shells = new Map<ShellKind, Cesium.Entity>();

  const viewerLive = () => !viewer.isDestroyed();

  function removeWind() {
    wind?.dispose();
    wind = null;
  }

  function removeShell(kind: ShellKind) {
    const entity = shells.get(kind);
    if (entity && viewerLive()) viewer.entities.remove(entity);
    shells.delete(kind);
  }

  function sync() {
    if (disposed || !grid || !viewerLive()) return;
    if (toggles.wind && !wind) {
      try {
        wind = createWindLayer(viewer.scene, {
          field: weatherGridToWindField(grid),
          bounds: { ...grid.rectangle },
          pathCount: 900,
          paused: reducedMotion,
          alpha: 0.62,
        });
      } catch (error) {
        console.warn("wind streamline layer unavailable", error);
      }
    } else if (!toggles.wind && wind) {
      removeWind();
    }
    for (const kind of ["rain", "cloud", "humidity"] as const) {
      if (toggles[kind] && !shells.has(kind)) {
        try {
          shells.set(kind, addShellEntity(viewer, grid, kind));
        } catch (error) {
          console.warn(`weather shell ${kind} unavailable`, error);
        }
      } else if (!toggles[kind] && shells.has(kind)) {
        removeShell(kind);
      }
    }
    viewer.scene.requestRender();
  }

  const ready = fetchWeatherGrid(mode)
    .then((fetched) => {
      if (disposed || !viewerLive()) return false;
      grid = fetched;
      provenance = fetched.sourceLabel;
      sync();
      return true;
    })
    .catch((error) => {
      console.warn("weather grid fetch failed", error);
      return false;
    });

  return {
    setToggles(next: WeatherLayerToggles) {
      toggles = { ...next };
      sync();
    },
    get provenanceLabel() {
      return provenance;
    },
    ready,
    dispose() {
      if (disposed) return;
      disposed = true;
      removeWind();
      removeShell("rain");
      removeShell("cloud");
    },
  };
}

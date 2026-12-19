import { useEffect, useMemo, useRef, useState } from "react";
import * as Cesium from "cesium";
import "cesium/Build/Cesium/Widgets/widgets.css";
import "./MiniatureGlobe.css";

import type { AirportStatus, CascadeResponse } from "../types/cleartail";
import { sampleChainArc } from "./chainArc";
import { buildGlobeSceneModel, RUNWAY_BEARINGS, type GlobeSceneModel } from "./globeSceneModel";
import { arcDotPositions, offsetPoint, runwayGeometry } from "./globeGeometry";
import { cameraFocusForViewport } from "./globeCamera";
import { airportPointFor } from "./airportGeo";
import { opsCameraView, takeoffSample, taxiSample } from "./airportOps";
import {
  createWeatherLayerSession,
  type WeatherLayerSession,
  type WeatherLayerToggles,
} from "./weatherLayerManager";
import { bearingFromSamples, chaseViewForSample, type ChaseMode, type MovingCraftSample } from "./chaseCamera";
import { DetectionOverlayManager } from "./detectionOverlayManager";
import { dragLook, easeLook, keyLook, type LookState } from "./towerLook";

interface TrackingState {
  entityId: string;
  mode: ChaseMode;
}

interface MiniatureGlobeProps {
  airports: AirportStatus[];
  cascade: CascadeResponse;
  onSelectAirport?: (icao: string) => void;
  weatherToggles?: WeatherLayerToggles;
  opsAirport?: string | null;
  onOpsClose?: () => void;
  onTrackingChange?: (active: boolean) => void;
  onHoverAirport?: (icao: string | null) => void;
}

const BONE = "#e8e1d3";
const AMBER = "#f2a33c";
const CLEAR_CYAN = "#63d7df";
const LVP_RED = "#ff5d5d";
const HAZE = "#d8b06f";

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window !== "undefined" ? window.matchMedia("(prefers-reduced-motion: reduce)").matches : false
  );
  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return reduced;
}

function statusColor(status: "lvp" | "haze" | "clear"): Cesium.Color {
  if (status === "lvp") return Cesium.Color.fromCssColorString(LVP_RED);
  if (status === "haze") return Cesium.Color.fromCssColorString(HAZE);
  return Cesium.Color.fromCssColorString(CLEAR_CYAN);
}

function aircraftSvgDataUri(fill: string): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64"><path fill="${fill}" stroke="#071014" stroke-width="2" stroke-linejoin="round" d="M32 3 L36 23 L58 38 L58 44 L37 37 L35 53 L43 59 L43 62 L32 59 L21 62 L21 59 L29 53 L27 37 L6 44 L6 38 L28 23 Z"/></svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

function cartesianArray(positions: { lat: number; lon: number; heightM: number }[]): number[] {
  const flat: number[] = [];
  for (const position of positions) {
    flat.push(position.lon, position.lat, position.heightM);
  }
  return flat;
}

let fogTexture: HTMLCanvasElement | null = null;

function getFogTexture(): HTMLCanvasElement {
  if (fogTexture) return fogTexture;
  const canvas = document.createElement("canvas");
  canvas.width = 256;
  canvas.height = 256;
  const context = canvas.getContext("2d");
  if (!context) return canvas;

  context.clearRect(0, 0, 256, 256);
  context.globalCompositeOperation = "lighter";
  for (let index = 0; index < 22; index += 1) {
    const angle = index * 2.31;
    const radius = 12 + (index % 5) * 12;
    const x = 128 + Math.cos(angle) * (12 + (index % 4) * 14);
    const y = 128 + Math.sin(angle * 1.17) * (10 + (index % 3) * 15);
    const gradient = context.createRadialGradient(x, y, 2, x, y, radius);
    gradient.addColorStop(0, "rgba(232, 244, 248, 0.36)");
    gradient.addColorStop(0.48, "rgba(218, 235, 241, 0.16)");
    gradient.addColorStop(1, "rgba(218, 235, 241, 0)");
    context.fillStyle = gradient;
    context.fillRect(0, 0, 256, 256);
  }

  const maskCanvas = document.createElement("canvas");
  maskCanvas.width = 256;
  maskCanvas.height = 256;
  const maskContext = maskCanvas.getContext("2d");
  if (maskContext) {
    for (let index = 0; index < 9; index += 1) {
      const angle = index * 2.08;
      const x = 128 + Math.cos(angle) * (10 + (index % 3) * 18);
      const y = 128 + Math.sin(angle * 1.31) * (8 + (index % 4) * 15);
      const radius = 66 + (index % 4) * 15;
      const mask = maskContext.createRadialGradient(x, y, 10, x, y, radius);
      mask.addColorStop(0, "rgba(255,255,255,0.98)");
      mask.addColorStop(0.58, "rgba(255,255,255,0.78)");
      mask.addColorStop(1, "rgba(255,255,255,0)");
      maskContext.fillStyle = mask;
      maskContext.fillRect(0, 0, 256, 256);
    }
    context.globalCompositeOperation = "destination-in";
    context.drawImage(maskCanvas, 0, 0);
  }
  fogTexture = canvas;
  return canvas;
}

function fogAltitudeFade(viewer: Cesium.Viewer): number {
  const height = viewer.camera.positionCartographic.height;
  if (height >= 420_000) return 1;
  if (height <= 210_000) return 0;
  const t = (height - 210_000) / 210_000;
  return t * t * (3 - 2 * t);
}

function addRegionalFogMass(viewer: Cesium.Viewer, sceneModel: GlobeSceneModel, reducedMotion: boolean): void {
  const denseNorth = sceneModel.airports.some(
    (airport) => airport.status === "lvp" && airport.position.lat > 24
  );
  if (!denseNorth) return;
  viewer.entities.add({
    id: "regional-fog-mass",
    position: Cesium.Cartesian3.fromDegrees(78.2, 28.0, 900),
    ellipse: {
      semiMajorAxis: reducedMotion
        ? 560_000
        : new Cesium.CallbackProperty(
            () => 560_000 * (1 + 0.035 * Math.sin(performance.now() / 2600)),
            false
          ),
      semiMinorAxis: reducedMotion
        ? 255_000
        : new Cesium.CallbackProperty(
            () => 255_000 * (1 + 0.045 * Math.cos(performance.now() / 3100)),
            false
          ),
      height: 900,
      material: new Cesium.ImageMaterialProperty({
        image: getFogTexture(),
        color: new Cesium.CallbackProperty(
          () => {
            const pulse = reducedMotion ? 0.34 : 0.34 + 0.05 * Math.sin(performance.now() / 2800);
            return Cesium.Color.fromCssColorString("#dcebf0").withAlpha(pulse * fogAltitudeFade(viewer));
          },
          false
        ),
        transparent: true,
      }),
      outline: false,
    },
  });
}

function renderContextAirports(viewer: Cesium.Viewer, sceneModel: GlobeSceneModel): void {
  const dimBone = Cesium.Color.fromCssColorString(BONE);
  for (const airport of sceneModel.contextAirports) {
    const geometry = runwayGeometry(airport.position, airport.runwayBearingDeg, 0.55);
    viewer.entities.add({
      id: `context-${airport.icao}-runway`,
      corridor: {
        positions: Cesium.Cartesian3.fromDegreesArray([
          geometry.thresholds[0].lon,
          geometry.thresholds[0].lat,
          geometry.thresholds[1].lon,
          geometry.thresholds[1].lat,
        ]),
        width: geometry.widthM,
        height: 130,
        material: dimBone.withAlpha(0.15),
        outline: true,
        outlineColor: dimBone.withAlpha(0.25),
      },
    });

    const terminalPosition = Cesium.Cartesian3.fromDegrees(
      geometry.terminal.lon,
      geometry.terminal.lat,
      1500
    );
    viewer.entities.add({
      id: `context-${airport.icao}-terminal`,
      position: terminalPosition,
      orientation: Cesium.Transforms.headingPitchRollQuaternion(
        terminalPosition,
        new Cesium.HeadingPitchRoll(Cesium.Math.toRadians(airport.runwayBearingDeg), 0, 0)
      ),
      box: {
        dimensions: new Cesium.Cartesian3(13_500, 4_200, 3_000),
        material: dimBone.withAlpha(0.16),
        outline: false,
      },
    });

    viewer.entities.add({
      id: `context-${airport.icao}-point`,
      position: Cesium.Cartesian3.fromDegrees(airport.position.lon, airport.position.lat, 180),
      point: {
        pixelSize: 2.4,
        color: dimBone.withAlpha(0.42),
        outlineColor: dimBone.withAlpha(0.25),
        outlineWidth: 1,
        scaleByDistance: new Cesium.NearFarScalar(800_000, 1.25, 8_000_000, 0.65),
      },
    });
  }
}

function groundPositions(positions: { lat: number; lon: number }[]): number[] {
  const flat: number[] = [];
  for (const position of positions) flat.push(position.lon, position.lat);
  return flat;
}

const worldPrimitives: Cesium.PointPrimitiveCollection[] = [];

function renderScene(
  viewer: Cesium.Viewer,
  sceneModel: GlobeSceneModel,
  reducedMotion: boolean
): void {
  viewer.entities.removeAll();
  for (const primitive of worldPrimitives) {
    if (!viewer.isDestroyed()) viewer.scene.primitives.remove(primitive);
  }
  worldPrimitives.length = 0;
  addRegionalFogMass(viewer, sceneModel, reducedMotion);
  renderContextAirports(viewer, sceneModel);

  for (const airport of sceneModel.airports) {
    const center = Cesium.Cartesian3.fromDegrees(airport.position.lon, airport.position.lat, 0);
    const color = statusColor(airport.status);
    const geometry = runwayGeometry(airport.position, airport.runwayBearingDeg);

    if (airport.severity > 0) {
      for (let layer = 0; layer < 2; layer += 1) {
        const baseRadius = airport.fogRadiusM * (layer === 0 ? 0.72 : 1);
        const alpha = (layer === 0 ? 0.68 : 0.42) + airport.severity * 0.14;
        const driftAxisDeg = airport.runwayBearingDeg + 20;
        const driftAmplitudeM = 9_000 + layer * 4_500;
        const driftPeriodS = 110 + layer * 42;
        const driftPhase = airport.position.lon * 1.7 + layer * 2.1;
        const fogPosition = reducedMotion
          ? new Cesium.ConstantPositionProperty(
              Cesium.Cartesian3.fromDegrees(airport.position.lon, airport.position.lat, 1200 + layer * 3600)
            )
          : new Cesium.CallbackPositionProperty(() => {
              const slosh = Math.sin(performance.now() / (driftPeriodS * 1000) + driftPhase) * driftAmplitudeM;
              const point = offsetPoint(airport.position, driftAxisDeg, slosh);
              return Cesium.Cartesian3.fromDegrees(point.lon, point.lat, 1200 + layer * 3600);
            }, false);
        viewer.entities.add({
          id: `${airport.icao}-fog-${layer}`,
          position: fogPosition,
          ellipse: {
            semiMajorAxis: reducedMotion
              ? baseRadius
              : new Cesium.CallbackProperty(
                  () => baseRadius * (1 + 0.055 * Math.sin(performance.now() / (2100 + layer * 500) + airport.position.lon)),
                  false
                ),
            semiMinorAxis: reducedMotion
              ? baseRadius * 0.64
              : new Cesium.CallbackProperty(
                  () => baseRadius * 0.64 * (1 + 0.06 * Math.cos(performance.now() / (2400 + layer * 430) + airport.position.lat)),
                  false
                ),
            height: 1200 + layer * 3600,
            rotation: Cesium.Math.toRadians(airport.runwayBearingDeg + 20),
            material: new Cesium.ImageMaterialProperty({
              image: getFogTexture(),
              color: new Cesium.CallbackProperty(
                () => {
                  const pulse = reducedMotion ? alpha : alpha * (0.84 + 0.16 * Math.sin(performance.now() / (2500 + layer * 380)));
                  return Cesium.Color.fromCssColorString("#dcebf0").withAlpha(pulse * fogAltitudeFade(viewer));
                },
                false
              ),
              transparent: true,
            }),
            outline: false,
          },
        });
      }
    }

    const runwayColor = airport.status === "clear" ? color : Cesium.Color.fromCssColorString(AMBER);
    viewer.entities.add({
      id: `${airport.icao}-runway`,
      properties: { icao: airport.icao },
      corridor: {
        positions: Cesium.Cartesian3.fromDegreesArray([
          geometry.thresholds[0].lon,
          geometry.thresholds[0].lat,
          geometry.thresholds[1].lon,
          geometry.thresholds[1].lat,
        ]),
        width: geometry.widthM,
        height: 240,
        material: runwayColor.withAlpha(airport.onRotation ? 0.62 : 0.38),
        outline: true,
        outlineColor: runwayColor.withAlpha(airport.onRotation ? 0.95 : 0.58),
      },
    });
    viewer.entities.add({
      id: `${airport.icao}-runway-centerline`,
      properties: { icao: airport.icao },
      polyline: {
        positions: Cesium.Cartesian3.fromDegreesArrayHeights([
          geometry.thresholds[0].lon,
          geometry.thresholds[0].lat,
          520,
          geometry.thresholds[1].lon,
          geometry.thresholds[1].lat,
          520,
        ]),
        width: airport.onRotation ? 3.2 : 2.1,
        clampToGround: false,
        material: new Cesium.PolylineGlowMaterialProperty({
          color: Cesium.Color.fromCssColorString(BONE).withAlpha(airport.onRotation ? 0.9 : 0.56),
          glowPower: 0.12,
        }),
      },
    });

    const terminalPosition = Cesium.Cartesian3.fromDegrees(
      geometry.terminal.lon,
      geometry.terminal.lat,
      2400
    );
    const orientation = Cesium.Transforms.headingPitchRollQuaternion(
      terminalPosition,
      new Cesium.HeadingPitchRoll(Cesium.Math.toRadians(airport.runwayBearingDeg), 0, 0)
    );
    viewer.entities.add({
      id: `${airport.icao}-terminal`,
      properties: { icao: airport.icao },
      position: terminalPosition,
      orientation,
      box: {
        dimensions: new Cesium.Cartesian3(40_000, 13_000, 11_000),
        material: Cesium.Color.fromCssColorString("#172126").withAlpha(airport.onRotation ? 0.92 : 0.72),
        outline: true,
        outlineColor: Cesium.Color.fromCssColorString(BONE).withAlpha(0.68),
      },
    });

    viewer.entities.add({
      id: `${airport.icao}-apron`,
      position: Cesium.Cartesian3.fromDegrees(geometry.apron.lon, geometry.apron.lat, 140),
      ellipse: {
        semiMajorAxis: 21_000,
        semiMinorAxis: 13_000,
        height: 140,
        rotation: Cesium.Math.toRadians(airport.runwayBearingDeg),
        material: Cesium.Color.fromCssColorString(AMBER).withAlpha(airport.onRotation ? 0.18 : 0.08),
        outline: true,
        outlineColor: Cesium.Color.fromCssColorString(AMBER).withAlpha(0.35),
      },
    });

    viewer.entities.add({
      id: `${airport.icao}-status-ring`,
      properties: { icao: airport.icao },
      position: center,
      ellipse: {
        semiMajorAxis: airport.onRotation ? 20_000 : 14_000,
        semiMinorAxis: airport.onRotation ? 20_000 : 14_000,
        height: 90,
        material: Cesium.Color.TRANSPARENT,
        outline: true,
        outlineColor: color.withAlpha(airport.onRotation ? 0.82 : 0.42),
        outlineWidth: airport.onRotation ? 3 : 1.5,
      },
    });

    viewer.entities.add({
      id: airport.icao,
      position: center,
      properties: { icao: airport.icao },
      point: {
        pixelSize: airport.onRotation ? 5.5 : 4,
        color,
        outlineColor: Cesium.Color.fromCssColorString(BONE),
        outlineWidth: 1.3,
        scaleByDistance: new Cesium.NearFarScalar(800_000, 1.2, 8_000_000, 0.55),
      },
      label: {
        text: airport.icao,
        font: '600 11px "IBM Plex Mono", monospace',
        fillColor: Cesium.Color.fromCssColorString(BONE).withAlpha(airport.onRotation ? 0.95 : 0.66),
        outlineColor: Cesium.Color.BLACK.withAlpha(0.72),
        outlineWidth: 3,
        style: Cesium.LabelStyle.FILL_AND_OUTLINE,
        pixelOffset: new Cesium.Cartesian2(0, -20),
        scaleByDistance: new Cesium.NearFarScalar(900_000, 1, 8_000_000, 0.62),
      },
    });
  }

  for (const [index, leg] of sceneModel.legs.entries()) {
    const warm = leg.fogged ? Cesium.Color.fromCssColorString(AMBER) : Cesium.Color.fromCssColorString(CLEAR_CYAN);
    viewer.entities.add({
      id: `rotation-ribbon-${index}-${leg.from}-${leg.to}`,
      corridor: {
        positions: Cesium.Cartesian3.fromDegreesArray(groundPositions(leg.positions)),
        width: leg.ribbonWidthM,
        height: leg.ribbonHeightM,
        material: warm.withAlpha(leg.fogged ? 0.34 : 0.2),
        outline: false,
      },
    });
    viewer.entities.add({
      id: `rotation-leg-${index}-${leg.from}-${leg.to}`,
      polyline: {
        positions: Cesium.Cartesian3.fromDegreesArrayHeights(cartesianArray(leg.positions)),
        width: leg.fogged ? 8.5 : 6.2,
        arcType: Cesium.ArcType.NONE,
        material: new Cesium.PolylineGlowMaterialProperty({
          color: warm.withAlpha(leg.fogged ? 0.95 : 0.74),
          glowPower: leg.fogged ? 0.2 : 0.12,
        }),
      },
    });

    for (const [dotIndex, position] of arcDotPositions(leg.positions, 2).entries()) {
      viewer.entities.add({
        id: `rotation-dot-${index}-${dotIndex}-${leg.from}-${leg.to}`,
        position: Cesium.Cartesian3.fromDegrees(position.lon, position.lat, position.heightM + 900),
        point: {
          pixelSize: leg.fogged ? 5 : 3.5,
          color: warm.withAlpha(leg.fogged ? 0.92 : 0.68),
          outlineColor: warm.withAlpha(0.16),
          outlineWidth: 1,
          scaleByDistance: new Cesium.NearFarScalar(800_000, 1.25, 8_000_000, 0.72),
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
      });
    }
  }

  const trafficColor = Cesium.Color.fromCssColorString("#9fcbd0");
  for (const [index, leg] of sceneModel.trafficLegs.entries()) {
    viewer.entities.add({
      id: `traffic-ribbon-${index}-${leg.from}-${leg.to}`,
      corridor: {
        positions: Cesium.Cartesian3.fromDegreesArray(groundPositions(leg.positions)),
        width: leg.ribbonWidthM,
        height: leg.ribbonHeightM,
        material: trafficColor.withAlpha(0.065),
        outline: false,
      },
    });
  }

  const trafficImage = aircraftSvgDataUri("#bfd2cf");
  for (const plane of sceneModel.trafficAircraft) {
    const leg = sceneModel.trafficLegs[plane.legIndex];
    if (!leg) continue;
    const sampleAt = () => {
      const elapsed = reducedMotion ? 0 : performance.now() / 1000;
      const rawPhase = reducedMotion ? plane.phase : (plane.phase + elapsed * plane.speedPerSecond) % 1;
      const directedPhase = plane.direction === 1 ? rawPhase : 1 - rawPhase;
      return sampleChainArc([leg], directedPhase);
    };
    viewer.entities.add({
      id: `aircraft-${plane.id}`,
      position: new Cesium.CallbackPositionProperty(() => {
        const sample = sampleAt();
        return Cesium.Cartesian3.fromDegrees(sample.lon, sample.lat, sample.heightM + 1800);
      }, false),
      billboard: {
        image: trafficImage,
        width: plane.pixelSize,
        height: plane.pixelSize,
        rotation: new Cesium.CallbackProperty(() => {
          const bearing = sampleAt().bearingDeg + (plane.direction === 1 ? 0 : 180);
          return -Cesium.Math.toRadians(bearing);
        }, false),
        color: Cesium.Color.WHITE.withAlpha(0.66),
        scaleByDistance: new Cesium.NearFarScalar(800_000, 1.15, 8_000_000, 0.78),
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      },
    });
  }

  // global theater: dim airport points across the planet in one cheap primitive
  // collection, and small aircraft glyphs moving along the long-haul lanes
  const worldPoints = new Cesium.PointPrimitiveCollection();
  const worldPointColor = Cesium.Color.fromCssColorString("#8fb8bb").withAlpha(0.5);
  for (const airport of sceneModel.worldAirports) {
    worldPoints.add({
      position: Cesium.Cartesian3.fromDegrees(airport.lon, airport.lat, 200),
      pixelSize: 2.6,
      color: worldPointColor,
    });
  }
  viewer.scene.primitives.add(worldPoints);
  worldPrimitives.push(worldPoints);

  const worldImage = aircraftSvgDataUri("#bfd2cf");
  for (const plane of sceneModel.worldTrafficAircraft) {
    const leg = sceneModel.worldTrafficLegs[plane.legIndex];
    if (!leg) continue;
    const sampleAt = () => {
      const elapsed = reducedMotion ? 0 : performance.now() / 1000;
      const rawPhase = reducedMotion ? plane.phase : (plane.phase + elapsed * plane.speedPerSecond) % 1;
      const directedPhase = plane.direction === 1 ? rawPhase : 1 - rawPhase;
      return sampleChainArc([leg], directedPhase);
    };
    viewer.entities.add({
      id: `aircraft-${plane.id}`,
      position: new Cesium.CallbackPositionProperty(() => {
        const sample = sampleAt();
        return Cesium.Cartesian3.fromDegrees(sample.lon, sample.lat, sample.heightM + 1800);
      }, false),
      billboard: {
        image: worldImage,
        width: plane.pixelSize,
        height: plane.pixelSize,
        rotation: new Cesium.CallbackProperty(() => {
          const bearing = sampleAt().bearingDeg + (plane.direction === 1 ? 0 : 180);
          return -Cesium.Math.toRadians(bearing);
        }, false),
        color: Cesium.Color.WHITE.withAlpha(0.5),
        scaleByDistance: new Cesium.NearFarScalar(800_000, 1.1, 8_000_000, 0.85),
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      },
    });
  }

  const aircraftImage = aircraftSvgDataUri("#f6f1e7");
  for (const plane of sceneModel.aircraft) {
    const sampleAt = () => {
      const elapsed = reducedMotion ? 0 : performance.now() / 1000;
      const phase = reducedMotion ? plane.phase : (plane.phase + elapsed * plane.speedPerSecond) % 1;
      return sampleChainArc(sceneModel.legs, phase);
    };
    viewer.entities.add({
      id: `aircraft-${plane.id}`,
      position: new Cesium.CallbackPositionProperty(() => {
        const sample = sampleAt();
        return Cesium.Cartesian3.fromDegrees(sample.lon, sample.lat, sample.heightM + 2500);
      }, false),
      billboard: {
        image: aircraftImage,
        width: 38,
        height: 38,
        rotation: new Cesium.CallbackProperty(() => -Cesium.Math.toRadians(sampleAt().bearingDeg), false),
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      },
    });
  }
}

function setupBaseLayers(viewer: Cesium.Viewer, isDisposed: () => boolean): void {
  Cesium.ArcGisMapServerImageryProvider.fromUrl(
    "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer",
    { enablePickFeatures: false }
  )
    .then((provider) => {
      if (isDisposed()) return;
      const layer = viewer.imageryLayers.addImageryProvider(provider);
      layer.brightness = 0.54;
      layer.contrast = 1.18;
      layer.saturation = 0.34;
      layer.gamma = 0.86;
    })
    .catch(() => {
      if (isDisposed()) return;
      const layer = viewer.imageryLayers.addImageryProvider(
        new Cesium.OpenStreetMapImageryProvider({ url: "https://tile.openstreetmap.org/" })
      );
      layer.brightness = 0.32;
      layer.contrast = 1.25;
      layer.saturation = 0.3;
    });

}

function GlobeFallback({ sceneModel }: { sceneModel: GlobeSceneModel }) {
  const minLat = 11;
  const maxLat = 34;
  const minLon = 69;
  const maxLon = 91;
  const project = (lat: number, lon: number) => ({
    x: ((lon - minLon) / (maxLon - minLon)) * 100,
    y: 100 - ((lat - minLat) / (maxLat - minLat)) * 100,
  });
  return (
    <div className="miniature-globe miniature-globe-fallback" role="img" aria-label="Schematic map fallback of Indian airport fog states">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <rect width="100" height="100" rx="4" fill="#071014" />
        {sceneModel.trafficLegs.map((leg) => {
          const first = leg.positions[0];
          const last = leg.positions[leg.positions.length - 1];
          const a = project(first.lat, first.lon);
          const b = project(last.lat, last.lon);
          return <line key={`traffic-${leg.from}-${leg.to}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={CLEAR_CYAN} strokeWidth="0.18" opacity="0.24" />;
        })}
        {sceneModel.contextAirports.map((airport) => {
          const point = project(airport.position.lat, airport.position.lon);
          return <circle key={`context-${airport.icao}`} cx={point.x} cy={point.y} r="0.34" fill={BONE} opacity="0.35" />;
        })}
        {sceneModel.legs.map((leg) => {
          const first = leg.positions[0];
          const last = leg.positions[leg.positions.length - 1];
          const a = project(first.lat, first.lon);
          const b = project(last.lat, last.lon);
          return <line key={`${leg.from}-${leg.to}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={leg.fogged ? AMBER : CLEAR_CYAN} strokeWidth="0.7" />;
        })}
        {sceneModel.airports.map((airport) => {
          const point = project(airport.position.lat, airport.position.lon);
          return <circle key={airport.icao} cx={point.x} cy={point.y} r={airport.onRotation ? 1.25 : 0.75} fill={airport.status === "lvp" ? LVP_RED : airport.status === "haze" ? HAZE : CLEAR_CYAN} />;
        })}
      </svg>
      <p>globe unavailable · schematic airport state fallback</p>
    </div>
  );
}

function sampleCraftPosition(viewer: Cesium.Viewer, entityId: string): MovingCraftSample | null {
  const entity = viewer.entities.getById(entityId);
  if (!entity || !entity.position) return null;
  const cartesian = entity.position.getValue(Cesium.JulianDate.now());
  if (!cartesian) return null;
  const cartographic = Cesium.Cartographic.fromCartesian(cartesian);
  return {
    position: {
      lat: Cesium.Math.toDegrees(cartographic.latitude),
      lon: Cesium.Math.toDegrees(cartographic.longitude),
    },
    heightM: cartographic.height,
    bearingDeg: 0,
  };
}

export default function MiniatureGlobe({ airports, cascade, onSelectAirport, weatherToggles, opsAirport, onOpsClose, onTrackingChange, onHoverAirport }: MiniatureGlobeProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const creditRef = useRef<HTMLDivElement | null>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const detectionRef = useRef<DetectionOverlayManager | null>(null);
  const hudSpeedRef = useRef<HTMLSpanElement | null>(null);
  const hudAltRef = useRef<HTMLSpanElement | null>(null);
  const hudHdgRef = useRef<HTMLSpanElement | null>(null);
  const hudPrevRef = useRef<{ sample: MovingCraftSample; atMs: number } | null>(null);
  const hoverRef = useRef<typeof onHoverAirport>(onHoverAirport);
  hoverRef.current = onHoverAirport;
  const selectRef = useRef(onSelectAirport);
  const weatherSessionRef = useRef<WeatherLayerSession | null>(null);
  const reducedMotion = useReducedMotion();
  const [failed, setFailed] = useState(false);
  const [tracking, setTracking] = useState<TrackingState | null>(null);
  const trackingRef = useRef<TrackingState | null>(null);
  const prevSampleRef = useRef<MovingCraftSample | null>(null);
  const sceneModel = useMemo(() => buildGlobeSceneModel(airports, cascade), [airports, cascade]);
  const defaultToggles = useMemo(() => ({ wind: true, rain: true, cloud: true, humidity: true }), []);
  const activeToggles = weatherToggles ?? defaultToggles;

  useEffect(() => {
    trackingRef.current = tracking;
    onTrackingChange?.(Boolean(tracking));
  }, [tracking, onTrackingChange]);

  useEffect(() => {
    selectRef.current = onSelectAirport;
  }, [onSelectAirport]);

  useEffect(() => {
    const host = hostRef.current;
    const credits = creditRef.current;
    if (!host || !credits) return;
    let disposed = false;
    let viewer: Cesium.Viewer;
    let handler: Cesium.ScreenSpaceEventHandler | undefined;
    let swoop: () => void = () => {};
    let swoopFallback = 0;
    try {
      viewer = new Cesium.Viewer(host, {
        animation: false,
        baseLayer: false,
        baseLayerPicker: false,
        fullscreenButton: false,
        geocoder: false,
        homeButton: false,
        infoBox: false,
        navigationHelpButton: false,
        sceneModePicker: false,
        selectionIndicator: false,
        timeline: false,
        scene3DOnly: true,
        shouldAnimate: true,
        targetFrameRate: 30,
        creditContainer: credits,
        creditViewport: credits,
        msaaSamples: 4,
        requestRenderMode: false,
        contextOptions: {
          webgl: {
            alpha: false,
            antialias: true,
          },
        },
      });
      viewerRef.current = viewer;
      if (host.parentElement) {
        detectionRef.current = new DetectionOverlayManager(viewer, host.parentElement);
      }
      if (import.meta.env.DEV) {
        const debugWindow = window as unknown as {
          __cleartailViewer?: Cesium.Viewer;
          __cleartailCesium?: typeof Cesium;
        };
        debugWindow.__cleartailViewer = viewer;
        debugWindow.__cleartailCesium = Cesium;
      }
      viewer.scene.globe.baseColor = Cesium.Color.BLACK;
      viewer.scene.globe.showGroundAtmosphere = true;
      if (viewer.scene.skyAtmosphere) {
        viewer.scene.skyAtmosphere.hueShift = -0.05;
        viewer.scene.skyAtmosphere.saturationShift = -0.18;
        viewer.scene.skyAtmosphere.brightnessShift = -0.12;
      }
      viewer.scene.screenSpaceCameraController.minimumZoomDistance = 850_000;
      viewer.scene.screenSpaceCameraController.maximumZoomDistance = 18_000_000;
      const focus = cameraFocusForViewport(window.innerWidth);
      // establishing shot: the whole living planet, swooping into the india
      // cascade theater when the intro dismisses (or shortly after load for
      // returning visitors who skip it)
      viewer.camera.setView({
        destination: Cesium.Cartesian3.fromDegrees(38, 26, 15_500_000),
        orientation: {
          heading: Cesium.Math.toRadians(0),
          pitch: Cesium.Math.toRadians(-86),
          roll: 0,
        },
      });
      let swooped = false;
      swoop = () => {
        if (swooped || viewer.isDestroyed()) return;
        swooped = true;
        viewer.camera.flyTo({
          destination: Cesium.Cartesian3.fromDegrees(focus.lon, focus.lat, focus.heightM),
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-82.5),
            roll: 0,
          },
          duration: 4.2,
        });
      };
      window.addEventListener("cleartail:enter", swoop, { once: true });
      swoopFallback = window.setTimeout(swoop, 2600);
      setupBaseLayers(viewer, () => disposed);
      let lastHoverIcao: string | null = null;
      handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
      handler.setInputAction((event: Cesium.ScreenSpaceEventHandler.PositionedEvent) => {
        const pickedObjects = viewer.scene.drillPick(event.position) as Array<{ id?: Cesium.Entity }>;
        let handled = false;
        for (const picked of pickedObjects) {
          const entity = picked?.id;
          if (!(entity instanceof Cesium.Entity)) continue;
          const entityId = entity.id;
          if (
            typeof entityId === "string" &&
            (entityId.startsWith("ops-takeoff-") || entityId.startsWith("ops-taxi-"))
          ) {
            setTracking({ entityId, mode: "cockpit" });
            handled = true;
            break;
          }
          if (typeof entityId === "string" && entityId.startsWith("aircraft-rotation-")) {
            setTracking((current) =>
              current?.entityId === entityId ? current : { entityId, mode: current?.mode ?? "chase" }
            );
            handled = true;
            break;
          }
          const icao = entity.properties?.icao?.getValue(Cesium.JulianDate.now()) as string | undefined;
          if (icao) {
            selectRef.current?.(icao);
            handled = true;
            break;
          }
        }
        if (!handled && trackingRef.current) setTracking(null);
      }, Cesium.ScreenSpaceEventType.LEFT_CLICK);
    let lastHoverPick = 0;
    handler.setInputAction((event: Cesium.ScreenSpaceEventHandler.MotionEvent) => {
      const nowMs = performance.now();
      if (nowMs - lastHoverPick < 90) return;
      lastHoverPick = nowMs;
      if (!hoverRef.current) return;
      const picked = viewer.scene.pick(event.endPosition) as { id?: Cesium.Entity } | undefined;
      const entity = picked?.id;
      let icao: string | null = null;
      if (entity instanceof Cesium.Entity) {
        icao = (entity.properties?.icao?.getValue(Cesium.JulianDate.now()) as string | undefined) ?? null;
      }
      if (icao !== lastHoverIcao) {
        lastHoverIcao = icao;
        hoverRef.current?.(icao);
      }
      viewer.scene.canvas.style.cursor = icao ? "pointer" : "";
    }, Cesium.ScreenSpaceEventType.MOUSE_MOVE);
      viewer.scene.postRender.addEventListener(() => {
        const active = trackingRef.current;
        if (!active || viewer.isDestroyed()) return;
        const sample = sampleCraftPosition(viewer, active.entityId);
        if (!sample) {
          setTracking(null);
          return;
        }
        sample.bearingDeg = bearingFromSamples(prevSampleRef.current, sample, 90);
        prevSampleRef.current = sample;
        if (active.mode === "cockpit") {
          const nowMs = performance.now();
          const prev = hudPrevRef.current;
          let knots = 0;
          if (prev) {
            const dtS = (nowMs - prev.atMs) / 1000;
            if (dtS > 0) {
              const dLat = (sample.position.lat - prev.sample.position.lat) * 111_320;
              const dLon =
                (sample.position.lon - prev.sample.position.lon) *
                111_320 *
                Math.cos((sample.position.lat * Math.PI) / 180);
              const dAlt = sample.heightM - prev.sample.heightM;
              // the miniature world exaggerates distances ~40x; rescale so the
              // readout sits in a believable aerodynamic band
              knots = (Math.hypot(dLat, dLon, dAlt) / dtS) * 1.944 * 0.025;
            }
          }
          hudPrevRef.current = { sample, atMs: nowMs };
          if (hudSpeedRef.current) hudSpeedRef.current.textContent = String(Math.max(0, Math.round(knots)));
          if (hudAltRef.current) hudAltRef.current.textContent = String(Math.max(0, Math.round(sample.heightM * 3.281)));
          if (hudHdgRef.current) hudHdgRef.current.textContent = `${String(Math.round((sample.bearingDeg + 360) % 360)).padStart(3, "0")}°`;
        }
        const view = chaseViewForSample(sample, active.mode);
        viewer.camera.setView({
          destination: Cesium.Cartesian3.fromDegrees(view.lon, view.lat, view.heightM),
          orientation: {
            heading: Cesium.Math.toRadians(view.headingDeg),
            pitch: Cesium.Math.toRadians(view.pitchDeg),
            roll: 0,
          },
        });
      });
    } catch (error) {
      console.warn("miniature globe failed to initialize", error);
      setFailed(true);
      return;
    }
    return () => {
      disposed = true;
      window.clearTimeout(swoopFallback);
      window.removeEventListener("cleartail:enter", swoop);
      handler?.destroy();
      detectionRef.current?.dispose();
      detectionRef.current = null;
      viewerRef.current = null;
      if (!viewer.isDestroyed()) viewer.destroy();
    };
  }, []);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || failed) return;
    try {
      renderScene(viewer, sceneModel, reducedMotion);
    } catch (error) {
      console.error("miniature globe scene failed", error);
      setFailed(true);
    }
  }, [sceneModel, reducedMotion, failed]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || failed) return;
    const session = createWeatherLayerSession(viewer, cascade.mode, activeToggles, reducedMotion);
    weatherSessionRef.current = session;
    return () => {
      if (weatherSessionRef.current === session) weatherSessionRef.current = null;
      session.dispose();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cascade.mode, failed, reducedMotion]);

  useEffect(() => {
    weatherSessionRef.current?.setToggles(activeToggles);
  }, [activeToggles.wind, activeToggles.rain, activeToggles.cloud, activeToggles.humidity]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!tracking) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setTracking(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tracking]);

  useEffect(() => {
    if (!tracking || tracking.mode !== "chase" || opsAirport) return;
    detectionRef.current?.setTargets([
      {
        entityId: tracking.entityId,
        accent: AMBER,
        label: () => ["TRK ROTATION", "SCHEMATIC MOTION"],
      },
    ]);
    return () => detectionRef.current?.setTargets([]);
  }, [tracking, opsAirport]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !opsAirport) return;
    const point = airportPointFor(opsAirport);
    if (!point) return;
    setTracking(null);
    const bearing = RUNWAY_BEARINGS[opsAirport] ?? 110;
    const runway = runwayGeometry(point, bearing);
    const view = opsCameraView(point, runway);
    const basePosition = Cesium.Cartesian3.fromDegrees(view.lon, view.lat, view.heightM);
    const controller = viewer.scene.screenSpaceCameraController;
    controller.enableRotate = false;
    controller.enableTranslate = false;
    controller.enableZoom = false;
    controller.enableTilt = false;
    controller.enableLook = false;
    let lookActive = false;
    const lookTarget: LookState = { yawDeg: 0, pitchDeg: 0 };
    let lookCurrent: LookState = { yawDeg: 0, pitchDeg: 0 };
    let lastLookFrame = performance.now();
    viewer.camera.flyTo({
      destination: basePosition,
      orientation: {
        heading: Cesium.Math.toRadians(view.headingDeg),
        pitch: Cesium.Math.toRadians(view.pitchDeg),
        roll: 0,
      },
      duration: 2.2,
      complete: () => {
        lookActive = true;
      },
    });
    const lookListener = () => {
      if (!lookActive || viewer.isDestroyed()) return;
      if (trackingRef.current) return;
      const nowMs = performance.now();
      const dtMs = nowMs - lastLookFrame;
      lastLookFrame = nowMs;
      lookCurrent = easeLook(lookCurrent, lookTarget, dtMs);
      viewer.camera.setView({
        destination: basePosition,
        orientation: {
          heading: Cesium.Math.toRadians(view.headingDeg + lookCurrent.yawDeg),
          pitch: Cesium.Math.toRadians(view.pitchDeg + lookCurrent.pitchDeg),
          roll: 0,
        },
      });
    };
    viewer.scene.postRender.addEventListener(lookListener);
    let dragOrigin: { x: number; y: number } | null = null;
    const canvas = viewer.scene.canvas;
    const onPointerDown = (event: PointerEvent) => {
      dragOrigin = { x: event.clientX, y: event.clientY };
    };
    const onPointerMove = (event: PointerEvent) => {
      if (!dragOrigin) return;
      const dx = event.clientX - dragOrigin.x;
      const dy = event.clientY - dragOrigin.y;
      dragOrigin = { x: event.clientX, y: event.clientY };
      const next = dragLook(lookTarget, dx, dy);
      lookTarget.yawDeg = next.yawDeg;
      lookTarget.pitchDeg = next.pitchDeg;
    };
    const onPointerUp = () => {
      dragOrigin = null;
    };
    canvas.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    const opsImage = aircraftSvgDataUri("#f6f1e7");
    const spawn = performance.now() / 1000;
    const entities: Cesium.Entity[] = [];
    const takeoffEntity = viewer.entities.add({
      id: `ops-takeoff-${opsAirport}`,
      position: new Cesium.CallbackPositionProperty(() => {
        const phase = reducedMotion ? 0.18 : ((performance.now() / 1000 - spawn) / 52) % 1;
        const sample = takeoffSample(runway, phase);
        return Cesium.Cartesian3.fromDegrees(sample.position.lon, sample.position.lat, sample.heightM + 900);
      }, false),
      billboard: {
        image: opsImage,
        width: 34,
        height: 34,
        rotation: new Cesium.CallbackProperty(() => {
          const phase = reducedMotion ? 0.18 : ((performance.now() / 1000 - spawn) / 52) % 1;
          return -Cesium.Math.toRadians(takeoffSample(runway, phase).bearingDeg);
        }, false),
        color: new Cesium.CallbackProperty(() => {
          const phase = reducedMotion ? 0.18 : ((performance.now() / 1000 - spawn) / 52) % 1;
          return Cesium.Color.WHITE.withAlpha(takeoffSample(runway, phase).visible ? 1 : 0);
        }, false),
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      },
    });
    const taxiEntity = viewer.entities.add({
      id: `ops-taxi-${opsAirport}`,
      position: new Cesium.CallbackPositionProperty(() => {
        const phase = reducedMotion ? 0.3 : ((performance.now() / 1000 - spawn) / 110) % 1;
        const sample = taxiSample(runway, phase);
        return Cesium.Cartesian3.fromDegrees(sample.position.lon, sample.position.lat, sample.heightM + 700);
      }, false),
      billboard: {
        image: opsImage,
        width: 26,
        height: 26,
        rotation: new Cesium.CallbackProperty(() => {
          const phase = reducedMotion ? 0.3 : ((performance.now() / 1000 - spawn) / 110) % 1;
          return -Cesium.Math.toRadians(taxiSample(runway, phase).bearingDeg);
        }, false),
        color: Cesium.Color.WHITE.withAlpha(0.85),
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      },
    });
    entities.push(takeoffEntity, taxiEntity);
    const feet = (meters: number) => `${Math.round(meters * 3.281)}FT`;
    detectionRef.current?.setTargets([
      {
        entityId: `ops-takeoff-${opsAirport}`,
        accent: CLEAR_CYAN,
        label: () => {
          const phase = reducedMotion ? 0.18 : ((performance.now() / 1000 - spawn) / 52) % 1;
          const sample = takeoffSample(runway, phase);
          if (!sample.visible) return [];
          const airborne = sample.heightM > 120;
          return ["TRK-01 DEP", airborne ? `CLB ${feet(sample.heightM)}` : "T/O ROLL"];
        },
      },
      {
        entityId: `ops-taxi-${opsAirport}`,
        accent: "#9fcbd0",
        label: () => ["TRK-02 GND", "TAXI"],
      },
    ]);
    // isolate the airfield: hide every entity that does not belong to this
    // airport so neighbouring exaggerated models do not overlap the ops view
    const hidden: Array<{ entity: Cesium.Entity; show: boolean }> = [];
    for (const entity of viewer.entities.values) {
      const id = String(entity.id ?? "");
      if (id === opsAirport || id.startsWith(`${opsAirport}-`) || id.startsWith("ops-")) continue;
      hidden.push({ entity, show: entity.show });
      entity.show = false;
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (trackingRef.current) {
          setTracking(null);
        } else {
          onOpsClose?.();
        }
        return;
      }
      if (!trackingRef.current && event.key.startsWith("Arrow")) {
        const next = keyLook(lookTarget, event.key);
        lookTarget.yawDeg = next.yawDeg;
        lookTarget.pitchDeg = next.pitchDeg;
        event.preventDefault();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      viewer.scene.postRender.removeEventListener(lookListener);
      canvas.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      controller.enableRotate = true;
      controller.enableTranslate = true;
      controller.enableZoom = true;
      controller.enableTilt = true;
      controller.enableLook = true;
      detectionRef.current?.setTargets([]);
      for (const entry of hidden) entry.entity.show = entry.show;
      for (const entity of entities) {
        if (!viewer.isDestroyed()) viewer.entities.remove(entity);
      }
      if (!viewer.isDestroyed()) {
        const focus = cameraFocusForViewport(window.innerWidth);
        viewer.camera.flyTo({
          destination: Cesium.Cartesian3.fromDegrees(focus.lon, focus.lat, focus.heightM),
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-82.5),
            roll: 0,
          },
          duration: 1.8,
        });
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opsAirport, reducedMotion]);

  if (failed) return <GlobeFallback sceneModel={sceneModel} />;
  return (
    <div className="miniature-globe" aria-label="Interactive miniature airfield globe">
      <div ref={hostRef} className="miniature-globe-canvas" />
      <div ref={creditRef} className="miniature-globe-credits" />
      <div className="miniature-globe-scrim" aria-hidden="true" />
      {tracking?.mode === "cockpit" && (
        <div className="hud-overlay" aria-hidden="true">
          <span className="hud-corner hud-corner-tl" />
          <span className="hud-corner hud-corner-tr" />
          <span className="hud-corner hud-corner-bl" />
          <span className="hud-corner hud-corner-br" />
          <span className="hud-reticle" />
          <div className="hud-readout hud-readout-hdg">
            <em>hdg</em>
            <span ref={hudHdgRef}>000°</span>
          </div>
          <div className="hud-readout hud-readout-gs">
            <em>gs</em>
            <span ref={hudSpeedRef}>0</span>
            <em>kt</em>
          </div>
          <div className="hud-readout hud-readout-alt">
            <em>alt</em>
            <span ref={hudAltRef}>0</span>
            <em>ft</em>
          </div>
        </div>
      )}
      {tracking && (
        <div className="tracking-chip" role="group" aria-label="Aircraft tracking controls">
          <span className="tracking-label">tracking rotation · schematic motion</span>
          <button
            type="button"
            className={tracking.mode === "chase" ? "active" : ""}
            aria-pressed={tracking.mode === "chase"}
            onClick={() => setTracking((current) => (current ? { ...current, mode: "chase" } : current))}
          >
            chase
          </button>
          <button
            type="button"
            className={tracking.mode === "cockpit" ? "active" : ""}
            aria-pressed={tracking.mode === "cockpit"}
            onClick={() => setTracking((current) => (current ? { ...current, mode: "cockpit" } : current))}
          >
            cockpit
          </button>
          <button type="button" onClick={() => setTracking(null)}>release</button>
        </div>
      )}
    </div>
  );
}

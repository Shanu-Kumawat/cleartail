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
import { addPhotorealisticTiles } from "./photorealisticTiles";
import { WORLD_AIRPORT_ELEVATIONS_M, WORLD_RUNWAYS } from "./worldRunways";
import { arrivalSample, dioramaLayout, opsCameraView, parkedSpots, takeoffSample, taxiSample } from "./airportOps";
import { trueCameraView, trueFieldCenter, trueFieldLayout } from "./trueField";
import { opsCallsign } from "./opsCallsigns";
import {
  createWeatherLayerSession,
  type WeatherLayerSession,
  type WeatherLayerToggles,
} from "./weatherLayerManager";
import { bearingFromSamples, chaseViewForSample, type ChaseMode, type MovingCraftSample } from "./chaseCamera";
import { DetectionOverlayManager } from "./detectionOverlayManager";
import { dragLook, easeLook, keyLook, type LookState } from "./towerLook";
import { BASE_FOV_RAD, continuousTargetFov, easeFov, stepFov, zoomFactor } from "./opticalZoom";
import { nearestWithinPx, surfacePointVisible } from "./screenPick";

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
      id: `rotation-leg-${index}-${leg.from}-${leg.to}`,
      polyline: {
        positions: Cesium.Cartesian3.fromDegreesArrayHeights(cartesianArray(leg.positions)),
        width: leg.fogged ? 4.5 : 3.5,
        arcType: Cesium.ArcType.NONE,
        material: new Cesium.PolylineGlowMaterialProperty({
          color: warm.withAlpha(leg.fogged ? 0.88 : 0.66),
          glowPower: leg.fogged ? 0.09 : 0.07,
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
      id: { icao: airport.icao },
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
        width: 20,
        height: 20,
        rotation: new Cesium.CallbackProperty(() => -Cesium.Math.toRadians(sampleAt().bearingDeg), false),
      },
    });
  }
}

function setupBaseLayers(viewer: Cesium.Viewer, isDisposed: () => boolean): void {
  // the darkened imagery exists for the no-tiles fallback look. once google's
  // photogrammetry mesh is live it IS the base — wherever a tile is still
  // streaming, the mesh's own coarse lod shows through instead. letting the
  // near-black fallback imagery poke through mesh gaps is what read as
  // "brown-black patchwork" when panning. gods-eye ships the same setup:
  // no imagery base layer under the tileset at all.
  const dark = (layer: Cesium.ImageryLayer, brightness: number, contrast: number, saturation: number, gamma?: number) => {
    layer.brightness = brightness;
    layer.contrast = contrast;
    layer.saturation = saturation;
    if (gamma !== undefined) layer.gamma = gamma;
  };
  Cesium.ArcGisMapServerImageryProvider.fromUrl(
    "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer",
    { enablePickFeatures: false }
  )
    .then((provider) => {
      if (isDisposed()) return;
      const layer = viewer.imageryLayers.addImageryProvider(provider);
      dark(layer, 0.54, 1.18, 0.34, 0.86);
      applyImmersiveVisibility(viewer);
    })
    .catch(() => {
      if (isDisposed()) return;
      const layer = viewer.imageryLayers.addImageryProvider(
        new Cesium.OpenStreetMapImageryProvider({ url: "https://tile.openstreetmap.org/" })
      );
      dark(layer, 0.32, 1.25, 0.3);
      applyImmersiveVisibility(viewer);
    });

}

/**
 * the planet wears two skins and never both at once: the darkened imagery is
 * the theatre look the worldview keeps even though the key is present; the
 * photoreal mesh is for airfields. ops tower / cockpit tracking takes the
 * mesh, everything else keeps the dark planet. hidden tilesets also stop
 * streaming, so the dark worldview costs no mesh bandwidth at all
 */
function applyImmersiveVisibility(viewer: Cesium.Viewer): void {
  const immersive = Boolean(
    (viewer as unknown as { __ctImmersive?: boolean }).__ctImmersive
  );
  for (let index = 0; index < viewer.scene.primitives.length; index += 1) {
    const primitive = viewer.scene.primitives.get(index);
    if (primitive instanceof Cesium.Cesium3DTileset) primitive.show = immersive;
  }
  for (let index = 0; index < viewer.imageryLayers.length; index += 1) {
    viewer.imageryLayers.get(index).show = !immersive;
  }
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
  const zoomRef = useRef<HTMLSpanElement | null>(null);
  const cockpitLookRef = useRef<{ target: LookState; current: LookState; lastFrameMs: number }>({
    target: { yawDeg: 0, pitchDeg: 0 },
    current: { yawDeg: 0, pitchDeg: 0 },
    lastFrameMs: 0,
  });
  const hudLadderRef = useRef<HTMLDivElement | null>(null);
  const hoverRef = useRef<typeof onHoverAirport>(onHoverAirport);
  hoverRef.current = onHoverAirport;
  const selectRef = useRef(onSelectAirport);
  const weatherSessionRef = useRef<WeatherLayerSession | null>(null);
  const tilesActiveRef = useRef(false);
  const reducedMotion = useReducedMotion();
  const [failed, setFailed] = useState(false);
  const [tracking, setTracking] = useState<TrackingState | null>(null);
  const trackingRef = useRef<TrackingState | null>(null);
  const opsRef = useRef<string | null>(opsAirport ?? null);
  opsRef.current = opsAirport ?? null;
  const prevSampleRef = useRef<MovingCraftSample | null>(null);
  const sceneModel = useMemo(() => buildGlobeSceneModel(airports, cascade), [airports, cascade]);
  // wind alone defaults on: the animated streamlines carry the weather story
  // without veiling the earth. rain and cloud are deliberate opt-in overlays.
  const defaultToggles = useMemo(() => ({ wind: true, rain: false, cloud: false }), []);
  const activeToggles = weatherToggles ?? defaultToggles;

  useEffect(() => {
    trackingRef.current = tracking;
    onTrackingChange?.(Boolean(tracking));
  }, [tracking, onTrackingChange]);

  useEffect(() => {
    selectRef.current = onSelectAirport;
  }, [onSelectAirport]);

  // picking a flight must visibly move the world — a silent redraw of the
  // cascade thread reads as if nothing happened. frame the new rotation.
  const prevFlightRef = useRef(cascade.flight);
  useEffect(() => {
    if (prevFlightRef.current === cascade.flight) return;
    prevFlightRef.current = cascade.flight;
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    if (opsRef.current || trackingRef.current) return;
    const points = cascade.hops
      .map((hop) => airportPointFor(hop.airport))
      .filter((point): point is NonNullable<typeof point> => Boolean(point));
    if (points.length === 0) return;
    const latC = points.reduce((sum, point) => sum + point.lat, 0) / points.length;
    const lonC = points.reduce((sum, point) => sum + point.lon, 0) / points.length;
    const latSpan = Math.max(...points.map((point) => point.lat)) - Math.min(...points.map((point) => point.lat));
    const lonSpan = Math.max(...points.map((point) => point.lon)) - Math.min(...points.map((point) => point.lon));
    const spanM = Math.max(latSpan, lonSpan) * 111_000;
    const height = Math.max(1_600_000, spanM * 1.6);
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(lonC, latC, height),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-90),
        roll: 0,
      },
      duration: 2.4,
    });
  }, [cascade]);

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
          __ctViewer?: Cesium.Viewer;
          __cleartailViewer?: Cesium.Viewer;
          __cleartailCesium?: typeof Cesium;
        };
        debugWindow.__ctViewer = viewer;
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
      void addPhotorealisticTiles(viewer, () => disposed).then((tileset) => {
        tilesActiveRef.current = Boolean(tileset);
        if (!tileset || viewer.isDestroyed()) return;
        // the dark imagery stays — it IS the worldview's look now. the mesh
        // surfaces only where the tower/cockpit takes over
        applyImmersiveVisibility(viewer);
      });
      let lastHoverIcao: string | null = null;
      handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
      // clicking an airport must move the world, not just open a panel — a silent
      // readout makes the globe feel dead. tower/cockpit own the camera when active.
      const flyToAirport = (icao: string) => {
        if (opsRef.current || trackingRef.current) return;
        const point = airportPointFor(icao);
        if (!point) return;
        window.clearTimeout(swoopFallback);
        window.removeEventListener("cleartail:enter", swoop);
        viewer.camera.flyTo({
          destination: Cesium.Cartesian3.fromDegrees(point.lon, point.lat, 700_000),
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-90),
            roll: 0,
          },
          duration: 2.2,
        });
      };
      handler.setInputAction((event: Cesium.ScreenSpaceEventHandler.PositionedEvent) => {
        const pickedObjects = viewer.scene.drillPick(event.position) as Array<{
          id?: Cesium.Entity | { icao?: string };
          primitive?: unknown;
        }>;
        let handled = false;
        for (const picked of pickedObjects) {
          // world theater airports are point primitives, not entities — their
          // pick payload carries the icao directly
          const primitiveId = picked?.id;
          if (
            primitiveId &&
            !(primitiveId instanceof Cesium.Entity) &&
            typeof primitiveId === "object" &&
            typeof primitiveId.icao === "string"
          ) {
            selectRef.current?.(primitiveId.icao);
            flyToAirport(primitiveId.icao);
            handled = true;
            break;
          }
          const entity = picked?.id;
          if (!(entity instanceof Cesium.Entity)) continue;
          const entityId = entity.id;
          if (
            typeof entityId === "string" &&
            entityId.startsWith("ops-takeoff-") ||
            entityId.startsWith("ops-taxi-") ||
            entityId.startsWith("ops-arrival-")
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
            flyToAirport(icao);
            handled = true;
            break;
          }
        }
        if (!handled) {
          // proximity picking: exact primitive hits miss fast aircraft and
          // two-pixel airport dots — users aim at the screen region instead
          // mouse events are canvas-relative but worldToWindowCoordinates is
          // window-relative — the canvas sits below the navbar, so without
          // this correction every proximity test is off by the offset
          const canvasRect = viewer.scene.canvas.getBoundingClientRect();
          const canvasX = event.position.x + canvasRect.left;
          const canvasY = event.position.y + canvasRect.top;
          const projectEntity = (entityId: string) => {
            const entity = viewer.entities.getById(entityId);
            if (!entity?.position) return null;
            // aircraft in the hidden repositioning leg must not be clickable —
            // entering a cockpit you cannot see feels like a bug
            const tint = entity.billboard?.color?.getValue(Cesium.JulianDate.now()) as Cesium.Color | undefined;
            if (tint && tint.alpha < 0.05) return null;
            const cartesian = entity.position.getValue(Cesium.JulianDate.now());
            if (!cartesian) return null;
            const win = Cesium.SceneTransforms.worldToWindowCoordinates(viewer.scene, cartesian);
            return win ? { key: entityId, x: win.x, y: win.y } : null;
          };
          if (opsRef.current) {
            const moverIds = viewer.entities.values
              .map((entity) => String(entity.id ?? ""))
              .filter((id) => /^ops-(takeoff|arrival|taxi)/.test(id));
            const candidates = moverIds.map(projectEntity).filter((c): c is NonNullable<typeof c> => c !== null);
            const hit = nearestWithinPx(candidates, canvasX, canvasY, 64);
            if (hit) {
              setTracking({ entityId: hit, mode: "cockpit" });
              handled = true;
            }
          }
          if (!handled) {
            const candidates: Array<{ key: string; x: number; y: number }> = [];
            const cameraPosition = viewer.camera.position;
            for (const airport of sceneModel.worldAirports) {
              const cartesian = Cesium.Cartesian3.fromDegrees(airport.lon, airport.lat, 200);
              // skip the far side of the planet: without the horizon test
              // occluded airports project through the globe and steal clicks
              if (!surfacePointVisible(
                [cartesian.x, cartesian.y, cartesian.z],
                [cameraPosition.x, cameraPosition.y, cameraPosition.z],
                6_360_000
              )) continue;
              const win = Cesium.SceneTransforms.worldToWindowCoordinates(viewer.scene, cartesian);
              if (win) candidates.push({ key: airport.icao, x: win.x, y: win.y });
            }
            const hit = nearestWithinPx(candidates, canvasX, canvasY, 28);
            if (hit) {
              selectRef.current?.(hit);
              flyToAirport(hit);
              handled = true;
            }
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
      const picked = viewer.scene.pick(event.endPosition) as
        | { id?: Cesium.Entity | { icao?: string } }
        | undefined;
      const payload = picked?.id;
      let icao: string | null = null;
      if (payload instanceof Cesium.Entity) {
        icao = (payload.properties?.icao?.getValue(Cesium.JulianDate.now()) as string | undefined) ?? null;
      } else if (payload && typeof payload === "object" && typeof payload.icao === "string") {
        icao = payload.icao;
      }
      if (!icao) {
        // hover uses the same proximity courtesy as click — exact hits on
        // two-pixel dots are effectively impossible otherwise
        const candidates: Array<{ key: string; x: number; y: number }> = [];
        const hoverCamera = viewer.camera.position;
        for (const airport of sceneModel.worldAirports) {
          const cartesian = Cesium.Cartesian3.fromDegrees(airport.lon, airport.lat, 200);
          if (!surfacePointVisible(
            [cartesian.x, cartesian.y, cartesian.z],
            [hoverCamera.x, hoverCamera.y, hoverCamera.z],
            6_360_000
          )) continue;
          const win = Cesium.SceneTransforms.worldToWindowCoordinates(viewer.scene, cartesian);
          if (win) candidates.push({ key: airport.icao, x: win.x, y: win.y });
        }
        const hoverRect = viewer.scene.canvas.getBoundingClientRect();
        icao = nearestWithinPx(
          candidates,
          event.endPosition.x + hoverRect.left,
          event.endPosition.y + hoverRect.top,
          16
        );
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
              // readout sits in a believable aerodynamic band. in true-scale
              // ops distances are already real — no rescale.
              const rescale = tilesActiveRef.current && opsAirport ? 1 : 0.025;
              knots = (Math.hypot(dLat, dLon, dAlt) / dtS) * 1.944 * rescale;
            }
          }
          hudPrevRef.current = { sample, atMs: nowMs };
          if (hudSpeedRef.current) hudSpeedRef.current.textContent = String(Math.max(0, Math.round(knots)));
          if (hudAltRef.current) hudAltRef.current.textContent = String(Math.max(0, Math.round(sample.heightM * 3.281)));
          if (hudHdgRef.current) hudHdgRef.current.textContent = `${String(Math.round((sample.bearingDeg + 360) % 360)).padStart(3, "0")}°`;
        }
        // inside a photorealistic tower the mover heights are true-scale
        // height-above-surface: the chase camera re-adds the field elevation
        // and collapses its offsets to real-world distances. everywhere else
        // the miniature conventions stand.
        const trueScaleOps = tilesActiveRef.current && opsAirport ? opsAirport : null;
        const view = chaseViewForSample(sample, active.mode, trueScaleOps
          ? { trueScale: true, heightBaseM: WORLD_AIRPORT_ELEVATIONS_M[trueScaleOps] ?? 0 }
          : {});
        let headingDeg = view.headingDeg;
        let pitchDeg = view.pitchDeg;
        if (active.mode === "cockpit") {
          const look = cockpitLookRef.current;
          const nowMs = performance.now();
          const dtMs = look.lastFrameMs ? nowMs - look.lastFrameMs : 16;
          look.lastFrameMs = nowMs;
          look.current = easeLook(look.current, look.target, dtMs);
          headingDeg += look.current.yawDeg;
          pitchDeg += look.current.pitchDeg;
          if (hudLadderRef.current) {
            // the ladder slides opposite the camera pitch scaled to the lens
            // cone: one degree spans viewport/cone of the screen, so the shift
            // and the rung spacing both stretch as the zoom narrows the cone
            const frustum = viewer.camera.frustum as Cesium.PerspectiveFrustum;
            const fovDeg = ((frustum.fov ?? BASE_FOV_RAD) * 180) / Math.PI;
            const shiftVh = (-pitchDeg * 100) / fovDeg;
            hudLadderRef.current.style.transform = `translate(-50%, calc(-50% + ${shiftVh.toFixed(2)}vh))`;
          }
        }
        viewer.camera.setView({
          destination: Cesium.Cartesian3.fromDegrees(view.lon, view.lat, view.heightM),
          orientation: {
            heading: Cesium.Math.toRadians(headingDeg),
            pitch: Cesium.Math.toRadians(pitchDeg),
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
  }, [activeToggles.wind, activeToggles.rain, activeToggles.cloud]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!tracking) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setTracking(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tracking]);

  // cockpit look-around: drag or arrow keys scan the sky from the flightdeck,
  // eased the same way the tower scan is
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || tracking?.mode !== "cockpit") return;
    const look = cockpitLookRef.current;
    look.target = { yawDeg: 0, pitchDeg: 0 };
    look.current = { yawDeg: 0, pitchDeg: 0 };
    const canvas = viewer.scene.canvas;
    let dragOrigin: { x: number; y: number } | null = null;
    const onPointerDown = (event: PointerEvent) => {
      dragOrigin = { x: event.clientX, y: event.clientY };
    };
    const onPointerMove = (event: PointerEvent) => {
      if (!dragOrigin) return;
      const dx = event.clientX - dragOrigin.x;
      const dy = event.clientY - dragOrigin.y;
      dragOrigin = { x: event.clientX, y: event.clientY };
      const next = dragLook(look.target, dx, dy);
      look.target.yawDeg = next.yawDeg;
      look.target.pitchDeg = next.pitchDeg;
    };
    const onPointerUp = () => {
      dragOrigin = null;
    };
    const onKey = (event: KeyboardEvent) => {
      if (!event.key.startsWith("Arrow")) return;
      const next = keyLook(look.target, event.key);
      look.target.yawDeg = next.yawDeg;
      look.target.pitchDeg = next.pitchDeg;
      event.preventDefault();
    };
    canvas.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("keydown", onKey);
    return () => {
      canvas.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("keydown", onKey);
      look.target = { yawDeg: 0, pitchDeg: 0 };
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tracking?.mode, tracking?.entityId]);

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

  // optical zoom: the camera holds station and the lens cone narrows — the
  // tower binoculars / cockpit telescope feel. cesium's tile lod sharpens the
  // imagery as the cone tightens, which is the detail-with-zoom behaviour
  useEffect(() => {
    const viewer = viewerRef.current;
    const active = Boolean(opsAirport) || Boolean(tracking);
    if (!viewer || viewer.isDestroyed() || !active) return;
    const frustum = viewer.camera.frustum as Cesium.PerspectiveFrustum;
    const baseFov = frustum.fov ?? BASE_FOV_RAD;
    frustum.fov = baseFov;
    // continuous lens: the wheel scales a target cone and the frustum eases
    // toward it every frame — no notch steps, the gods-eye binocular feel.
    let targetFov = baseFov;
    const canvas = viewer.scene.canvas;
    let lastFrameMs = performance.now();
    const paintZoomState = (fovRad: number) => {
      const factor = zoomFactor(fovRad);
      if (zoomRef.current) {
        zoomRef.current.textContent = factor > 1.05 ? `zoom ${factor.toFixed(1)}×` : "";
      }
      if (hudLadderRef.current) {
        // rungs restake with the zoom: cone 60/factor degrees spans the
        // viewport, so one degree of pitch is 100*factor/60 vh of spacing
        hudLadderRef.current.querySelectorAll<HTMLElement>(".hud-ladder-rung").forEach((rung, index) => {
          const degrees = [20, 10, -10, -20][index] ?? 0;
          rung.style.top = `${((-degrees * 100 * factor) / 60).toFixed(2)}vh`;
        });
      }
    };
    const easeListener = () => {
      if (viewer.isDestroyed()) return;
      const nowMs = performance.now();
      const dtMs = nowMs - lastFrameMs;
      lastFrameMs = nowMs;
      const currentFov = frustum.fov ?? baseFov;
      const next = easeFov(currentFov, targetFov, dtMs);
      if (Math.abs(next - currentFov) > 1e-6) {
        frustum.fov = next;
      }
      paintZoomState(next);
    };
    viewer.scene.postRender.addEventListener(easeListener);
    const onWheel = (event: WheelEvent) => {
      targetFov = continuousTargetFov(targetFov, event.deltaY);
      event.preventDefault();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "+" || event.key === "=") targetFov = stepFov(targetFov, 1);
      else if (event.key === "-") targetFov = stepFov(targetFov, -1);
      else return;
      event.preventDefault();
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("keydown", onKey);
    return () => {
      canvas.removeEventListener("wheel", onWheel);
      window.removeEventListener("keydown", onKey);
      viewer.scene.postRender.removeEventListener(easeListener);
      if (!viewer.isDestroyed()) frustum.fov = baseFov;
      if (zoomRef.current) zoomRef.current.textContent = "";
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opsAirport, tracking?.entityId]);

  // the two-skin swap: tower/cockpit takes the photoreal mesh, the worldview
  // keeps its dark theatre imagery even though the tiles key is present —
  // photorealism belongs to airfields, the planet stays a stage
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed()) return;
    (viewer as unknown as { __ctImmersive?: boolean }).__ctImmersive =
      Boolean(opsAirport) || Boolean(tracking);
    applyImmersiveVisibility(viewer);
  }, [opsAirport, tracking]);

  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || viewer.isDestroyed() || !opsAirport) return;
    const point = airportPointFor(opsAirport);
    if (!point) return;
    setTracking(null);
    // when the photorealistic mesh is live the airport is a real place —
    // surveyed strips at true scale, a closeup camera. without it the
    // exaggerated miniature theatre stands exactly as it always did.
    const tiles = tilesActiveRef.current;
    const baked = WORLD_RUNWAYS[opsAirport] ?? [];
    const fallbackBearing = RUNWAY_BEARINGS[opsAirport] ?? 110;
    const fallbackStrip: [number, number, number, number, number] = [point.lat, point.lon, fallbackBearing, 10000, 150];
    const layout = tiles
      ? trueFieldLayout(baked.length > 0 ? baked : [fallbackStrip])
      : dioramaLayout(point, baked.length > 0 ? baked : [[0, 0, fallbackBearing, 10000]]);
    const runway = layout[0];
    const arrivalRunway = layout.length > 1 ? layout[1] : layout[0];
    const parallelCount = layout.filter(
      (strip) => Math.abs((((strip.bearingDeg - runway.bearingDeg) % 360) + 540) % 360 - 180) > 165
    ).length;
    const view = tiles
      ? trueCameraView(trueFieldCenter(layout), layout)
      : opsCameraView(point, runway, parallelCount);
    // fog is not stage dressing — it is the airport's replay state made visible.
    // radiation fog is a shallow slab: volumes are flat and wide, densest low.
    const airportState = airports.find((airport) => airport.icao === opsAirport);
    const visibilityM = airportState?.visibility_m ?? airportState?.rvr_m ?? 10_000;
    const fogged = Boolean(airportState?.lvp_active) || visibilityM < 1500;
    // visibility meters mapped to volume density: cat-iii days white the field out
    const fogDensity = visibilityM < 200 ? 1 : visibilityM < 600 ? 0.72 : visibilityM < 1500 ? 0.45 : 0.3;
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
    viewer.camera.cancelFlight();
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

    // when photorealistic mesh is live the airport surface IS the terrain —
    // diorama geometry must sit on it (field elevation + small clearance) or
    // the ballet buries/floats. without mesh the exaggerated miniature
    // layering stays exactly as it always was.
    // heights in tiles mode sit just off the real surface — the mesh carries
    // the pavement, the overlays only need to not z-fight it. craftBase is
    // zero because movers use RELATIVE_TO_GROUND there: their sampled height
    // is already height-above-surface, no elevation math at all.
    const elevationM = tiles ? (WORLD_AIRPORT_ELEVATIONS_M[opsAirport] ?? 0) : 0;
    const apronH = tiles ? elevationM + 35 : 140;
    const craftBase = tiles ? 0 : 900;

    // the tower view always builds its own diorama from real baked runway
    // layouts — the planet's zoomed-out single strips stay a stylisation, in
    // here the geometry is real (multi-runway fields get every strip)
    const dioramaColor = Cesium.Color.fromCssColorString("#aebfc2");
    // the static skin — strips, centerlines, fog — is rebuildable because in
    // tiles mode it must re-anchor to the real mesh surface: published field
    // elevations are orthometric (above the geoid) but cesium heights ride
    // the wgs84 ellipsoid, and the ~45m separation over the indian fog belt
    // floats every overlay half a runway-width off the real pavement at the
    // tower's grazing angles. measured against the mesh itself once streamed
    let staticEntities: Cesium.Entity[] = [];
    const buildStatics = (elevBaseM: number): void => {
      const stripCorridorH = tiles ? elevBaseM + 3 : 240;
      const stripCenterlineH = tiles ? elevBaseM + 4 : 520;
      for (const [stripIndex, strip] of layout.entries()) {
        staticEntities.push(
          viewer.entities.add({
            id: `ops-diorama-runway-${stripIndex}`,
            corridor: {
              positions: Cesium.Cartesian3.fromDegreesArray([
                strip.thresholds[0].lon,
                strip.thresholds[0].lat,
                strip.thresholds[1].lon,
                strip.thresholds[1].lat,
              ]),
              width: strip.widthM,
              height: stripCorridorH,
              material: dioramaColor.withAlpha(tiles ? 0.16 : 0.34),
              outline: true,
              outlineColor: dioramaColor.withAlpha(tiles ? 0.45 : 0.78),
            },
          }),
          viewer.entities.add({
            id: `ops-diorama-centerline-${stripIndex}`,
            polyline: {
              positions: Cesium.Cartesian3.fromDegreesArrayHeights([
                strip.thresholds[0].lon,
                strip.thresholds[0].lat,
                stripCenterlineH,
                strip.thresholds[1].lon,
                strip.thresholds[1].lat,
                stripCenterlineH,
              ]),
              width: 2.8,
              clampToGround: false,
              material: new Cesium.PolylineGlowMaterialProperty({
                color: Cesium.Color.fromCssColorString(BONE).withAlpha(0.85),
                glowPower: 0.12,
              }),
            },
          })
        );
      }
      if (fogged) {
        // nested shallow ellipsoid volumes: long flat lenses of murk hugging
        // the surface, densest nearest the ground — the shape radiation fog
        // actually takes. depth does the work: look across the field and the
        // far end drowns, look straight down and the thin layer barely veils —
        // exactly what a tower controller sees on a cat-iii morning.
        const center = trueFieldCenter(layout);
        const fogTint = Cesium.Color.fromCssColorString("#dfe4e6");
        const slabs: Array<{ radii: [number, number, number]; alpha: number }> = [
          { radii: [7200, 6200, 210], alpha: 0.24 },
          { radii: [5400, 4600, 130], alpha: 0.3 },
          { radii: [3600, 3100, 62], alpha: 0.42 },
        ];
        for (const [slabIndex, slab] of slabs.entries()) {
          const slabCenter = Cesium.Cartesian3.fromDegrees(
            center.lon,
            center.lat,
            elevBaseM + slab.radii[2] * 0.4
          );
          staticEntities.push(
            viewer.entities.add({
              id: `ops-fog-${opsAirport}-${slabIndex}`,
              position: slabCenter,
              ellipsoid: {
                radii: new Cesium.Cartesian3(slab.radii[0], slab.radii[1], slab.radii[2]),
                material: fogTint.withAlpha(slab.alpha * fogDensity),
                outline: false,
              },
            })
          );
        }
      }
      entities.push(...staticEntities);
    };

    // first skin on the published elevation estimate; tiles mode re-anchors
    // to the mesh itself once it streams (see the reanchor passes below)
    let staticBaseM = elevationM;
    buildStatics(staticBaseM);

    let reanchorTimer = 0;
    if (tiles) {
      // probes ride the aprons/terminals — off-pavement ground beside every
      // surveyed strip — and exclude the skin's own entities, so a re-anchor
      // never measures the overlay it is about to replace (the corridors sit
      // at exactly the float height and would poison the read back to it)
      // most-detailed or nothing: the synchronous sampler reads whatever the
      // pick camera's coarse lod has loaded, and before the mesh streams it
      // returns transient garbage tens of metres below the real surface —
      // anchoring the skin to that buries the whole ballet. the async sampler
      // waits for the finest tiles along the ray, and the sanity band rejects
      // anything implausibly far from the published field elevation
      const meshBaseHeight = async (): Promise<number | null> => {
        const positions: Cesium.Cartographic[] = [];
        for (const strip of layout) {
          for (const probePoint of [strip.apron, strip.terminal]) {
            positions.push(Cesium.Cartographic.fromDegrees(probePoint.lon, probePoint.lat));
          }
        }
        try {
          const results = await viewer.scene.sampleHeightMostDetailed(positions, staticEntities, 2);
          const reads = results
            .map((probeResult) => probeResult.height)
            .filter((hit) => hit !== undefined && Number.isFinite(hit));
          if (reads.length === 0) return null;
          // median: a clipped rooftop lies high, a drained dip lies low —
          // the field surface is the middle of the readings
          reads.sort((a, b) => a - b);
          const median = reads[Math.floor(reads.length / 2)];
          // band against the published elevation when there is one — fields
          // missing from the table have no estimate to disagree with, and any
          // real mesh read already beats the zero fallback their skin drew on
          if (elevationM > 0 && Math.abs(median - elevationM) > 120) return null;
          return median;
        } catch {
          return null;
        }
      };
      let reanchorPasses = 0;
      const reanchor = () => {
        if (viewer.isDestroyed()) return;
        reanchorPasses += 1;
        void meshBaseHeight().then((meshBase) => {
          if (viewer.isDestroyed()) return;
          if (meshBase !== null && Math.abs(meshBase - staticBaseM) > 2) {
            for (const stale of staticEntities) {
              viewer.entities.remove(stale);
              const at = entities.indexOf(stale);
              if (at >= 0) entities.splice(at, 1);
            }
            staticEntities = [];
            staticBaseM = meshBase;
            buildStatics(staticBaseM);
          }
          // passes serialise behind the mesh streaming itself — each one
          // either settles the skin finer or confirms it already sits right
          if (reanchorPasses < 5) reanchorTimer = window.setTimeout(reanchor, 2_000);
        });
      };
      reanchorTimer = window.setTimeout(reanchor, 2_400);
    }
    if (!tiles) {
      const terminalPosition = Cesium.Cartesian3.fromDegrees(runway.terminal.lon, runway.terminal.lat, 2400);
      entities.push(
        viewer.entities.add({
          id: "ops-diorama-terminal",
          position: terminalPosition,
          orientation: Cesium.Transforms.headingPitchRollQuaternion(
            terminalPosition,
            new Cesium.HeadingPitchRoll(Cesium.Math.toRadians(runway.bearingDeg), 0, 0)
          ),
          box: {
            dimensions: new Cesium.Cartesian3(26_000, 8_500, 3_800),
            material: Cesium.Color.fromCssColorString("#232f36").withAlpha(0.86),
            outline: true,
            outlineColor: Cesium.Color.fromCssColorString(BONE).withAlpha(0.6),
          },
        })
      );
    }
    if (!tiles) {
      entities.push(
        viewer.entities.add({
          id: "ops-diorama-apron",
          position: Cesium.Cartesian3.fromDegrees(runway.apron.lon, runway.apron.lat, apronH),
          ellipse: {
            semiMajorAxis: 21_000,
            semiMinorAxis: 13_000,
            height: apronH,
            rotation: Cesium.Math.toRadians(runway.bearingDeg),
            material: Cesium.Color.fromCssColorString(AMBER).withAlpha(0.12),
            outline: true,
            outlineColor: Cesium.Color.fromCssColorString(AMBER).withAlpha(0.32),
          },
        })
      );
    }

    // the ballet: departures and arrivals on separate strips when the field
    // has parallel runways, ground traffic shuttling, aircraft at the stands.
    // staggered cycles so the field never reads as a single looping trick
    interface MoverSpec {
      id: string;
      runway: typeof runway;
      sample: typeof takeoffSample;
      cycleSeconds: number;
      offsetPhase: number;
      size: number;
      label: (alt: string) => string[];
      restPhase: number;
    }
    const movers: MoverSpec[] = [
      {
        id: `ops-takeoff-${opsAirport}`,
        runway,
        sample: takeoffSample,
        cycleSeconds: 52,
        offsetPhase: 0,
        size: 34,
        restPhase: 0.18,
        label: (alt) => [`${opsCallsign(opsAirport, 0)} DEP`, alt],
      },
      {
        id: `ops-arrival-${opsAirport}`,
        runway: arrivalRunway,
        sample: arrivalSample,
        cycleSeconds: 64,
        offsetPhase: 0.55,
        size: 34,
        restPhase: 0.2,
        label: (alt) => [`${opsCallsign(opsAirport, 1)} ARR`, alt],
      },
      {
        id: `ops-taxi-${opsAirport}`,
        runway,
        sample: taxiSample,
        cycleSeconds: 110,
        offsetPhase: 0.3,
        size: 26,
        restPhase: 0.3,
        label: () => [`${opsCallsign(opsAirport, 2)} GND`, "TAXI"],
      },
      {
        id: `ops-taxi2-${opsAirport}`,
        runway: arrivalRunway,
        sample: taxiSample,
        cycleSeconds: 146,
        offsetPhase: 0.72,
        size: 26,
        restPhase: 0.55,
        label: () => [`${opsCallsign(opsAirport, 3)} GND`, "TAXI"],
      },
      {
        id: `ops-takeoff2-${opsAirport}`,
        runway: arrivalRunway,
        sample: takeoffSample,
        cycleSeconds: 71,
        offsetPhase: 0.35,
        size: 34,
        restPhase: 0.12,
        label: (alt) => [`${opsCallsign(opsAirport, 4)} DEP`, alt],
      },
    ];
    const feet = (meters: number) => `${Math.round(meters * 3.281)}FT`;
    const phaseFor = (mover: MoverSpec) =>
      reducedMotion
        ? mover.restPhase
        : (((performance.now() / 1000 - spawn) / mover.cycleSeconds + mover.offsetPhase) % 1);
    // aircraft emerge from murk as they close — the depth cue volumes can't
    // give screen-space billboards. beyond a visibility-scaled range they are
    // gone, like the real thing; on clear days nothing changes.
    const fogFadeFor = (lon: number, lat: number, heightM: number): number => {
      if (!fogged) return 1;
      const craft = Cesium.Cartesian3.fromDegrees(lon, lat, heightM + elevationM);
      const distance = Cesium.Cartesian3.distance(viewer.camera.position, craft);
      // visibility meters are the honest anchor: the reported runway visual
      // range becomes the range at which a glyph is truly gone
      const rvrM = Math.max(320, visibilityM * 1.6);
      if (distance >= rvrM) return 0;
      const near = rvrM * 0.45;
      if (distance <= near) return 1;
      return 1 - (distance - near) / (rvrM - near);
    };
    const detectionTargets = [];
    for (const mover of movers) {
      const sampleNow = () => mover.sample(mover.runway, phaseFor(mover));
      entities.push(
        viewer.entities.add({
          id: mover.id,
          position: new Cesium.CallbackPositionProperty(() => {
            const sample = sampleNow();
            return Cesium.Cartesian3.fromDegrees(sample.position.lon, sample.position.lat, sample.heightM + craftBase);
          }, false),
          billboard: {
            image: opsImage,
            // tiles mode shrinks the glyph toward plausibility and couples it
            // to the zoom lens — the cone narrows, the aircraft grows with
            // the mesh, like a real camera zoom. miniature theatre untouched.
            width: tiles ? Math.round(mover.size * 0.5) : mover.size,
            height: tiles ? Math.round(mover.size * 0.5) : mover.size,
            scale: tiles
              ? new Cesium.CallbackProperty(
                  () => zoomFactor((viewer.camera.frustum as Cesium.PerspectiveFrustum).fov ?? BASE_FOV_RAD) * 0.8,
                  false
                )
              : undefined,
            heightReference: tiles ? Cesium.HeightReference.RELATIVE_TO_GROUND : Cesium.HeightReference.NONE,
            verticalOrigin: new Cesium.CallbackProperty(
              () => (sampleNow().heightM > 3 ? Cesium.VerticalOrigin.CENTER : Cesium.VerticalOrigin.BOTTOM),
              false
            ),
            rotation: new Cesium.CallbackProperty(() => -Cesium.Math.toRadians(sampleNow().bearingDeg), false),
            color: new Cesium.CallbackProperty(
              () => {
                const sample = sampleNow();
                if (!sample.visible) return Cesium.Color.WHITE.withAlpha(0);
                return Cesium.Color.WHITE.withAlpha(fogFadeFor(sample.position.lon, sample.position.lat, sample.heightM));
              },
              false
            ),
          },
        })
      );
      detectionTargets.push({
        entityId: mover.id,
        accent: mover.id.includes("arrival") ? "#9fcbd0" : CLEAR_CYAN,
        visible: () => sampleNow().visible,
        // tiles mode clamps the glyph onto the mesh but the position property
        // stays unclamped — hand the bracket the mesh-riding anchor instead or
        // it frames air the geoid-separation away from the rendered aircraft
        anchorPosition: tiles
          ? () => {
              const sample = sampleNow();
              return Cesium.Cartesian3.fromDegrees(
                sample.position.lon,
                sample.position.lat,
                sample.heightM + staticBaseM
              );
            }
          : undefined,
        label: () => {
          const sample = sampleNow();
          if (!sample.visible) return [];
          if (sample.airborne || sample.heightM > 120) {
            const verb = mover.id.includes("arrival") ? "FINAL" : "CLB";
            return mover.label(`${verb} ${feet(sample.heightM)}`);
          }
          if (mover.id.includes("takeoff")) return mover.label("T/O ROLL");
          if (mover.id.includes("arrival")) return mover.label("ROLL-OUT");
          return mover.label("");
        },
      });
    }
    // parked aircraft at the stands — static density, but labelled like
    // everything else in frame: an airfield full of real operators
    const spots = parkedSpots(runway);
    for (const [index, spot] of spots.entries()) {
      entities.push(
        viewer.entities.add({
          id: `ops-parked-${opsAirport}-${index}`,
          position: Cesium.Cartesian3.fromDegrees(spot.position.lon, spot.position.lat, tiles ? 0 : 620),
          billboard: {
            image: opsImage,
            width: tiles ? 11 : 22,
            height: tiles ? 11 : 22,
            scale: tiles
              ? new Cesium.CallbackProperty(
                  () => zoomFactor((viewer.camera.frustum as Cesium.PerspectiveFrustum).fov ?? BASE_FOV_RAD) * 0.8,
                  false
                )
              : undefined,
            heightReference: tiles ? Cesium.HeightReference.RELATIVE_TO_GROUND : Cesium.HeightReference.NONE,
            verticalOrigin: tiles ? Cesium.VerticalOrigin.BOTTOM : Cesium.VerticalOrigin.CENTER,
            rotation: -Cesium.Math.toRadians(spot.bearingDeg),
            color: new Cesium.CallbackProperty(
              () => Cesium.Color.WHITE.withAlpha(0.55 * fogFadeFor(spot.position.lon, spot.position.lat, 0)),
              false
            ),
          },
        })
      );
    }
    for (let index = 0; index < spots.length; index += 1) {
      detectionTargets.push({
        entityId: `ops-parked-${opsAirport}-${index}`,
        accent: "#8f979e",
        label: () => [`${opsCallsign(opsAirport, 6 + index)}`, "STAND"],
      });
    }
    detectionRef.current?.setTargets(detectionTargets);

    // isolate the airfield: hide everything except what this view builds —
    // including the airport's own stylised planet-strip, which the real-layout
    // diorama replaces while the tower is active
    const hidden: Array<{ entity: Cesium.Entity; show: boolean }> = [];
    for (const entity of viewer.entities.values) {
      const id = String(entity.id ?? "");
      if (id.startsWith("ops-")) continue;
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
      window.clearTimeout(reanchorTimer);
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
        viewer.camera.cancelFlight();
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
      <div className={`miniature-globe-scrim${opsAirport || tracking ? " scrim-clear" : ""}`} aria-hidden="true" />
      {(opsAirport || tracking) && <span ref={zoomRef} className="zoom-readout" aria-hidden="true" />}
      {tracking?.mode === "cockpit" && (
        <div className="hud-overlay" aria-hidden="true">
          <span className="hud-corner hud-corner-tl" />
          <span className="hud-corner hud-corner-tr" />
          <span className="hud-corner hud-corner-bl" />
          <span className="hud-corner hud-corner-br" />
          <span className="hud-reticle" />
          <div className="hud-ladder" ref={hudLadderRef}>
            <span className="hud-ladder-line hud-ladder-horizon" />
            <span className="hud-ladder-line hud-ladder-rung" style={{ top: "-33.4vh" }}><em>20</em></span>
            <span className="hud-ladder-line hud-ladder-rung" style={{ top: "-16.7vh" }}><em>10</em></span>
            <span className="hud-ladder-line hud-ladder-rung hud-ladder-negative" style={{ top: "16.7vh" }}><em>10</em></span>
            <span className="hud-ladder-line hud-ladder-rung hud-ladder-negative" style={{ top: "33.4vh" }}><em>20</em></span>
          </div>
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

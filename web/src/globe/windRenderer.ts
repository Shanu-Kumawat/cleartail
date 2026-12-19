/**
 * Cesium wind-streamline renderer, adapted from God's Eye View
 * (https://github.com/bilawalsidhu/gods-eye-view), MIT License,
 * Copyright (c) 2026 Bilawal Sidhu. See web/THIRD_PARTY_NOTICES.md.
 *
 * Simplified for ClearTail's India window: one culling cell instead of the
 * 30-degree grouping, no draw-port contract, no test instrumentation. The
 * flowing-highlight material, the per-instance seed batch-table trick and
 * the far-hemisphere facing mask are the original author's design.
 */
import * as Cesium from "cesium";
import {
  bakeWindStreamlines,
  WIND_DISPLAY_HEIGHT_METERS,
  type WindBounds,
  type WindField,
} from "./windStreamlines";

const TIP_SPEED = 0.16;
const GHOST_ALPHA = 0.25;
const GHOST_ALPHA_PAUSED = 0.34;
const STEP_SECONDS = 0.032;
const DEFAULT_COLOR = "#80c9e6";

const FLOW_MATERIAL = `
in float v_windFacing;
czm_material czm_getMaterial(czm_materialInput materialInput)
{
    czm_material material = czm_getDefaultMaterial(materialInput);
    float pathId = floor(materialInput.st.s);
    float along = fract(materialInput.st.s);
    float offset = fract((pathId + 1.0) * 0.61803398875);
    float behind = fract(phaseTime * tipSpeed + offset - along);
    float tail = (1.0 - smoothstep(0.0, 0.32, behind));
    float tip = 1.0 - smoothstep(0.0, 0.045, behind);
    float ends = smoothstep(0.0, 0.055, along) * (1.0 - smoothstep(0.945, 1.0, along));
    float edge = 1.0 - smoothstep(0.26, 0.5, abs(materialInput.st.t - 0.5));
    float horizon = smoothstep(0.0, 0.065, v_windFacing);
    material.diffuse = mix(baseColor.rgb, vec3(0.91, 0.99, 1.0), tip);
    material.alpha = (ghostAlpha + 0.64 * tail + 0.16 * tip) * ends * edge * horizon * heightFade;
    return material;
}`;

export interface WindLayerSpec {
  field: WindField;
  bounds: WindBounds;
  pathCount?: number;
  color?: string;
  alpha?: number;
  paused?: boolean;
  heightM?: number;
}

export interface WindLayerHandle {
  setVisible(visible: boolean): void;
  setPaused(paused: boolean): void;
  dispose(): void;
  readonly pathCount: number;
}

export function createWindLayer(scene: Cesium.Scene, spec: WindLayerSpec): WindLayerHandle {
  const height = spec.heightM ?? WIND_DISPLAY_HEIGHT_METERS;
  const paths = bakeWindStreamlines(spec.field, {
    count: spec.pathCount ?? 1200,
    bounds: spec.bounds,
  });
  if (!paths.length) throw new RangeError("no wind streamlines run through this grid");

  let alpha = spec.alpha ?? 1;
  let paused = spec.paused === true;
  let shown = true;
  let disposed = false;
  let phaseTime = 0;
  let frameId: number | null = null;
  let lastTime: number | null = null;

  const material = new Cesium.Material({
    fabric: {
      type: "ClearTailWindStreamline",
      uniforms: {
        phaseTime: 0,
        ghostAlpha: GHOST_ALPHA,
        heightFade: alpha,
        tipSpeed: TIP_SPEED,
        baseColor: Cesium.Color.fromCssColorString(spec.color ?? DEFAULT_COLOR),
      },
      source: FLOW_MATERIAL,
    },
    translucent: () => true,
  });

  const base = new Cesium.PolylineMaterialAppearance({ material });
  const source = base.vertexShaderSource as string;
  if (!/void\s+main\s*\(\s*\)/.test(source) || !/v_st\.s\s*=\s*st\.s\s*;/.test(source)) {
    throw new Error("wind polyline shader entry unavailable in this cesium build");
  }
  const seededSource = source.replace(
    /v_st\.s\s*=\s*st\.s\s*;/,
    "v_st.s = st.s * 0.999 + czm_batchTable_windSeed(batchId);"
  );
  const vertexShaderSource = `out float v_windFacing;\n${seededSource}`.replace(
    /void\s+main\s*\(\s*\)\s*\{/,
    "void main() {\nvec3 windWorld = (czm_model * vec4(position3DHigh + position3DLow, 1.0)).xyz;\nv_windFacing = dot(normalize(windWorld), normalize(czm_viewerPositionWC - windWorld));\n"
  );

  const instances = paths.map((path) => {
    const positions = path.coordinates.map(([lon, lat]) =>
      Cesium.Cartesian3.fromDegrees(lon, lat, height)
    );
    const geometry = new Cesium.PolylineGeometry({
      positions,
      width: 2.4,
      arcType: Cesium.ArcType.NONE,
      vertexFormat: Cesium.PolylineMaterialAppearance.VERTEX_FORMAT,
    });
    return new Cesium.GeometryInstance({
      geometry,
      attributes: {
        windSeed: new Cesium.GeometryInstanceAttribute({
          componentDatatype: Cesium.ComponentDatatype.FLOAT,
          componentsPerAttribute: 1,
          value: [path.seed],
        }),
      },
    });
  });

  const appearance = new Cesium.PolylineMaterialAppearance({
    material,
    vertexShaderSource,
    translucent: true,
    renderState: { depthTest: { enabled: true }, depthMask: false },
  });

  const primitive = new Cesium.Primitive({
    show: false,
    geometryInstances: instances,
    appearance,
    asynchronous: true,
    allowPicking: false,
    releaseGeometryInstances: true,
    compressVertices: false,
  });
  scene.primitives.add(primitive);

  const sphere = Cesium.BoundingSphere.fromPoints(
    paths.flatMap((path) =>
      path.coordinates.filter((_, i) => i % 4 === 0).map(([lon, lat]) => Cesium.Cartesian3.fromDegrees(lon, lat, height))
    )
  );
  const occluder = new Cesium.Occluder(
    new Cesium.BoundingSphere(Cesium.Cartesian3.ZERO, Cesium.Ellipsoid.WGS84.minimumRadius),
    scene.camera.positionWC
  );

  const live = () => !scene.isDestroyed();
  const requestRender = () => {
    if (live()) scene.requestRender();
  };

  function cull() {
    if (!live()) return;
    const camera = scene.camera;
    const draws = shown && alpha > 0 && camera;
    let visible = false;
    if (draws) {
      occluder.cameraPosition = camera.positionWC;
      const volume = camera.frustum.computeCullingVolume(camera.positionWC, camera.directionWC, camera.upWC);
      visible =
        !primitive.isDestroyed() &&
        occluder.isBoundingSphereVisible(sphere) &&
        volume.computeVisibility(sphere) !== Cesium.Intersect.OUTSIDE;
    }
    if (!primitive.isDestroyed()) primitive.show = visible;
    return visible;
  }

  let cellVisible = false;
  const animating = () =>
    !disposed && shown && !paused && alpha > 0 && cellVisible && typeof document !== "undefined" && document.hidden !== true;

  function step(time: number) {
    frameId = null;
    if (!animating()) {
      lastTime = null;
      return;
    }
    const elapsed = lastTime === null ? null : (time - lastTime) / 1000;
    let moved = true;
    if (elapsed === null) phaseTime += 1 / 60;
    else if (elapsed >= STEP_SECONDS) phaseTime += elapsed;
    else moved = false;
    if (moved) {
      lastTime = time;
      material.uniforms.phaseTime = phaseTime % 10000;
      requestRender();
    }
    frameId = requestAnimationFrame(step);
  }

  function animate() {
    if (animating()) {
      if (frameId === null) frameId = requestAnimationFrame(step);
    } else if (frameId !== null) {
      cancelAnimationFrame(frameId);
      frameId = null;
      lastTime = null;
    }
  }

  const offPreRender = scene.preRender.addEventListener(() => {
    cellVisible = Boolean(cull());
    animate();
  });
  const onVisibility = () => {
    lastTime = null;
    animate();
  };
  if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
  requestRender();

  return {
    pathCount: paths.length,
    setVisible(visible: boolean) {
      if (disposed) return;
      shown = visible;
      if (!shown && !primitive.isDestroyed()) primitive.show = false;
      animate();
      requestRender();
    },
    setPaused(next: boolean) {
      if (disposed) return;
      paused = next;
      material.uniforms.ghostAlpha = paused ? GHOST_ALPHA_PAUSED : GHOST_ALPHA;
      animate();
      requestRender();
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      if (frameId !== null) cancelAnimationFrame(frameId);
      frameId = null;
      offPreRender();
      if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
      if (live() && scene.primitives && !scene.primitives.isDestroyed()) scene.primitives.remove(primitive);
      if (!primitive.isDestroyed()) primitive.destroy();
      if (!material.isDestroyed()) material.destroy();
      requestRender();
    },
  };
}

export function weatherGridToWindField(grid: {
  rectangle: { west: number; south: number; east: number; north: number };
  width: number;
  height: number;
  u: ArrayLike<number>;
  v: ArrayLike<number>;
}): WindField {
  const span = grid.rectangle.east - grid.rectangle.west;
  return {
    u: grid.u,
    v: grid.v,
    nx: grid.width,
    ny: grid.height,
    lo1: grid.rectangle.west,
    la1: grid.rectangle.north,
    dx: span / (grid.width - 1),
    dy: (grid.rectangle.north - grid.rectangle.south) / (grid.height - 1),
  };
}

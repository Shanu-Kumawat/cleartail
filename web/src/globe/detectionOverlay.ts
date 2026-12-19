/**
 * detectionOverlay.ts — machine-vision corner-bracket overlay math.
 *
 * Pure: no Cesium, no DOM. The manager in detectionOverlayManager.ts projects
 * entity positions to window coordinates and feeds them here.
 *
 * Visual language adapted from bilawalsidhu/gods-eye-view (MIT) — see
 * web/THIRD_PARTY_NOTICES.md. Corner brackets + a sparse mono tag, sized in
 * constant screen pixels like a tracking system, not physically scaled.
 */

export interface BracketSegment {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

/**
 * Eight segments forming the four open corners of a bracket box centred on
 * (x, y). Each corner is an L of two arms of length `arm`; the middle of each
 * edge stays open, which is what reads as "detection" rather than "rect".
 */
export function cornerBracketSegments(
  x: number,
  y: number,
  size: number,
  arm: number
): BracketSegment[] {
  const half = size / 2;
  const left = x - half;
  const right = x + half;
  const top = y - half;
  const bottom = y + half;
  return [
    // top-left
    { x1: left, y1: top, x2: left + arm, y2: top },
    { x1: left, y1: top, x2: left, y2: top + arm },
    // top-right
    { x1: right, y1: top, x2: right - arm, y2: top },
    { x1: right, y1: top, x2: right, y2: top + arm },
    // bottom-left
    { x1: left, y1: bottom, x2: left + arm, y2: bottom },
    { x1: left, y1: bottom, x2: left, y2: bottom - arm },
    // bottom-right
    { x1: right, y1: bottom, x2: right - arm, y2: bottom },
    { x1: right, y1: bottom, x2: right, y2: bottom - arm },
  ];
}

/**
 * Horizon visibility gate for a target on or above the ellipsoid. The target
 * is visible when the direction from the target toward the camera points
 * outward from the target's local radial — i.e. the target is on the camera's
 * side of the limb. All vectors plain xyz arrays; purely geometric.
 *
 * margin > 0 lets slightly-over-the-limb targets stay visible, which matches
 * how high-altitude craft remain observable past the geometric horizon.
 */
export function targetFacingCamera(
  targetXyz: readonly [number, number, number],
  cameraXyz: readonly [number, number, number],
  margin = 0.02
): boolean {
  const [tx, ty, tz] = targetXyz;
  const radialLen = Math.hypot(tx, ty, tz);
  if (radialLen === 0) return false;
  const nx = tx / radialLen;
  const ny = ty / radialLen;
  const nz = tz / radialLen;
  const cx = cameraXyz[0] - tx;
  const cy = cameraXyz[1] - ty;
  const cz = cameraXyz[2] - tz;
  const camLen = Math.hypot(cx, cy, cz);
  if (camLen === 0) return false;
  const dot = (nx * cx + ny * cy + nz * cz) / camLen;
  return dot > -margin;
}

export interface DetectionTagLayout {
  anchorX: number;
  anchorY: number;
  lines: string[];
}

/**
 * Tag anchor: top-right corner of the bracket, offset outward. Text is drawn
 * left-aligned starting at the anchor, one line per entry, smallest first so
 * the callsign rides the corner.
 */
export function tagLayout(x: number, y: number, size: number, lines: string[]): DetectionTagLayout {
  return {
    anchorX: x + size / 2 + 6,
    anchorY: y - size / 2,
    lines,
  };
}

/** Keep brackets on-screen: clamp a center point inside the viewport with padding. */
export function clampToViewport(
  x: number,
  y: number,
  width: number,
  height: number,
  pad: number
): [number, number] {
  return [
    Math.min(Math.max(x, pad), Math.max(pad, width - pad)),
    Math.min(Math.max(y, pad), Math.max(pad, height - pad)),
  ];
}

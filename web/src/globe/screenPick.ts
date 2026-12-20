/**
 * screenPick.ts — proximity picking in screen space.
 *
 * Small fast-moving targets (aircraft glyphs, two-pixel airport dots) cannot
 * be hit reliably by exact primitive picking — users aim at the *screen
 * region*, so selection happens in screen space with a generous radius.
 */

export interface ScreenCandidate<T> {
  key: T;
  x: number;
  y: number;
}

/** The nearest candidate within radiusPx of (x, y), or null. Ties break toward the closer key. */
export function nearestWithinPx<T>(
  candidates: Array<ScreenCandidate<T>>,
  x: number,
  y: number,
  radiusPx: number
): T | null {
  let best: T | null = null;
  let bestDistance = radiusPx;
  for (const candidate of candidates) {
    const distance = Math.hypot(candidate.x - x, candidate.y - y);
    if (distance <= bestDistance) {
      bestDistance = distance;
      best = candidate.key;
    }
  }
  return best;
}

/**
 * Horizon occlusion for a spherical earth: a surface point is visible only
 * inside the cap whose boundary is the camera's tangent horizon. Without this
 * the whole far side of the planet projects onto the screen as if it were
 * facing us — antipodal airports (argentina under india) stole hover and
 * clicks through the globe.
 *
 * Vectors are origin-centred cartesians in any consistent unit; radius is
 * the occluding sphere's radius in the same unit (default unit sphere).
 */
export function surfacePointVisible(
  point: readonly [number, number, number],
  camera: readonly [number, number, number],
  radius = 1
): boolean {
  const cameraLength = Math.hypot(camera[0], camera[1], camera[2]);
  const pointLength = Math.hypot(point[0], point[1], point[2]);
  if (cameraLength === 0 || pointLength === 0) return false;
  const cosAngle =
    (point[0] * camera[0] + point[1] * camera[1] + point[2] * camera[2]) / (cameraLength * pointLength);
  // tangent horizon: cos(cap half-angle) = radius / |camera|
  return cosAngle >= radius / cameraLength;
}

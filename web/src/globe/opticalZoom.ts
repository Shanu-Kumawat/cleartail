/**
 * opticalZoom.ts — zoom-lens semantics for tower and cockpit views.
 *
 * The camera stays fixed and the field of view narrows, the way a tower
 * controller's binoculars or a camera lens behaves — imagery detail sharpens
 * as the cone tightens because the tile lod is driven by screen-space error.
 * Pure math, framework-free, same as the rest of the lifted modules.
 */

export const BASE_FOV_RAD = (60 * Math.PI) / 180;
export const MIN_FOV_RAD = (3 * Math.PI) / 180;
const STEP_FACTOR = 1.22;

/** One zoom step. direction > 0 zooms in (narrows the cone), < 0 zooms out. */
export function stepFov(currentRad: number, direction: number): number {
  if (direction === 0) return currentRad;
  const next = direction > 0 ? currentRad / STEP_FACTOR : currentRad * STEP_FACTOR;
  return Math.min(BASE_FOV_RAD, Math.max(MIN_FOV_RAD, next));
}

/** Wheel events are noisy — accumulate and only step on full notches. */
export function wheelStep(accumulator: number, deltaY: number): { accumulator: number; step: number } {
  const next = accumulator + deltaY;
  if (next <= -100) return { accumulator: 0, step: 1 };
  if (next >= 100) return { accumulator: 0, step: -1 };
  return { accumulator: next, step: 0 };
}

export function zoomFactor(currentRad: number): number {
  return BASE_FOV_RAD / currentRad;
}

/**
 * Continuous lens control: wheel deltas scale the target cone directly —
 * no notch quantisation — and the frustum eases toward the target per frame.
 * This is the gods-eye binocular feel: the cone breathes with the wheel
 * instead of stepping through fixed stops.
 */
export function continuousTargetFov(currentTargetRad: number, wheelDeltaY: number): number {
  const scaled = currentTargetRad * Math.exp(wheelDeltaY * 0.0016);
  return Math.min(BASE_FOV_RAD, Math.max(MIN_FOV_RAD, scaled));
}

/**
 * Framerate-independent exponential approach. Half-life ~90ms: fast enough
 * to feel direct, slow enough to read as a lens rather than a cut.
 */
export function easeFov(currentRad: number, targetRad: number, dtMs: number): number {
  const blend = 1 - Math.exp(-dtMs / 90);
  return currentRad + (targetRad - currentRad) * Math.min(1, blend);
}

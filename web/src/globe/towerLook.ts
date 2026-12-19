/**
 * towerLook.ts — free-look policy for the tower vantage.
 *
 * Yaw/pitch offsets from the base camera orientation, driven by pointer drag
 * or arrow keys, eased toward their targets so the view glides rather than
 * snaps. Pure: no Cesium, no DOM.
 *
 * Look-around policy adapted from bilawalsidhu/gods-eye-view (MIT,
 * src/cockpitLook.js) — see web/THIRD_PARTY_NOTICES.md.
 */

export interface LookState {
  yawDeg: number;
  pitchDeg: number;
}

export const LOOK_DRAG_DEG_PER_PX = 0.12;
export const LOOK_KEY_STEP_DEG = 5;
export const LOOK_PITCH_LIMIT_DEG = 85;
export const LOOK_EASE_TAU_MS = 70;

/** Clamp pitch within vertical limits; yaw wraps naturally by the consumer. */
export function clampLook(state: LookState): LookState {
  return {
    yawDeg: state.yawDeg,
    pitchDeg: Math.max(-LOOK_PITCH_LIMIT_DEG, Math.min(LOOK_PITCH_LIMIT_DEG, state.pitchDeg)),
  };
}

/** Drag deltas in screen pixels → look offsets in degrees. Dragging right turns right. */
export function dragLook(state: LookState, dxPx: number, dyPx: number): LookState {
  return clampLook({
    yawDeg: state.yawDeg + dxPx * LOOK_DRAG_DEG_PER_PX,
    pitchDeg: state.pitchDeg - dyPx * LOOK_DRAG_DEG_PER_PX,
  });
}

/** Arrow key nudge, mirroring the gods-eye bridge look policy. */
export function keyLook(state: LookState, key: string): LookState {
  switch (key) {
    case "ArrowLeft":
      return clampLook({ ...state, yawDeg: state.yawDeg - LOOK_KEY_STEP_DEG });
    case "ArrowRight":
      return clampLook({ ...state, yawDeg: state.yawDeg + LOOK_KEY_STEP_DEG });
    case "ArrowUp":
      return clampLook({ ...state, pitchDeg: state.pitchDeg + LOOK_KEY_STEP_DEG });
    case "ArrowDown":
      return clampLook({ ...state, pitchDeg: state.pitchDeg - LOOK_KEY_STEP_DEG });
    default:
      return state;
  }
}

/**
 * Exponential ease toward the target: one tau closes ~63%, three close 95%.
 * Frame-rate independent.
 */
export function easeLook(current: LookState, target: LookState, dtMs: number): LookState {
  const alpha = 1 - Math.exp(-dtMs / LOOK_EASE_TAU_MS);
  return {
    yawDeg: current.yawDeg + (target.yawDeg - current.yawDeg) * alpha,
    pitchDeg: current.pitchDeg + (target.pitchDeg - current.pitchDeg) * alpha,
  };
}

/** Close enough to treat as settled — avoids infinite micro-updates. */
export function lookSettled(current: LookState, target: LookState): boolean {
  return Math.abs(current.yawDeg - target.yawDeg) < 0.05 && Math.abs(current.pitchDeg - target.pitchDeg) < 0.05;
}

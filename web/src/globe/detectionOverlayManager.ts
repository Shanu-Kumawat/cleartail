/**
 * detectionOverlayManager.ts — draws machine-vision corner brackets over
 * tracked entities on a canvas layered above the Cesium canvas.
 *
 * Visual language adapted from bilawalsidhu/gods-eye-view (MIT) — see
 * web/THIRD_PARTY_NOTICES.md.
 */

import * as Cesium from "cesium";
import { cornerBracketSegments, tagLayout, targetFacingCamera } from "./detectionOverlay";

export interface DetectionTarget {
  entityId: string;
  /** tag lines rendered beside the bracket; empty array = brackets only */
  label: () => string[];
  /** css color for the bracket strokes */
  accent: string;
  /**
   * false culls the bracket outright — a bracket over an invisible entity
   * frames empty air, which reads as a broken detection, not a hidden one
   */
  visible?: () => boolean;
  /**
   * where the bracket actually locks, when it differs from the entity's raw
   * position: RELATIVE_TO_GROUND billboards render clamped onto the mesh but
   * their position property stays at the unclamped height, so projecting the
   * raw anchor frames air tens of metres off the rendered glyph. supply the
   * mesh-corrected cartesian and the bracket lands on what the camera sees
   */
  anchorPosition?: () => Cesium.Cartesian3 | undefined;
}

const BRACKET_SIZE_PX = 30;
const BRACKET_ARM_PX = 9;

export class DetectionOverlayManager {
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D | null;
  private targets: DetectionTarget[] = [];
  private removeListener: (() => void) | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private destroyed = false;

  constructor(
    private viewer: Cesium.Viewer,
    host: HTMLElement
  ) {
    this.canvas = document.createElement("canvas");
    this.canvas.className = "detection-overlay-canvas";
    this.canvas.style.position = "absolute";
    this.canvas.style.inset = "0";
    this.canvas.style.pointerEvents = "none";
    this.canvas.style.zIndex = "3";
    host.appendChild(this.canvas);
    this.ctx = this.canvas.getContext("2d");
    this.syncSize();
    this.resizeObserver = new ResizeObserver(() => this.syncSize());
    this.resizeObserver.observe(host);
    const listener = () => this.draw();
    viewer.scene.postRender.addEventListener(listener);
    this.removeListener = () => viewer.scene.postRender.removeEventListener(listener);
  }

  setTargets(targets: DetectionTarget[]): void {
    this.targets = targets;
    if (targets.length === 0) this.clear();
  }

  dispose(): void {
    this.destroyed = true;
    this.removeListener?.();
    this.resizeObserver?.disconnect();
    this.canvas.remove();
  }

  private syncSize(): void {
    const parent = this.canvas.parentElement;
    if (!parent) return;
    const ratio = window.devicePixelRatio || 1;
    const rect = parent.getBoundingClientRect();
    this.canvas.width = Math.max(1, Math.round(rect.width * ratio));
    this.canvas.height = Math.max(1, Math.round(rect.height * ratio));
    this.canvas.style.width = `${rect.width}px`;
    this.canvas.style.height = `${rect.height}px`;
  }

  private clear(): void {
    this.ctx?.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  private draw(): void {
    const ctx = this.ctx;
    if (!ctx || this.destroyed || this.viewer.isDestroyed()) return;
    this.clear();
    if (this.targets.length === 0) return;
    const scene = this.viewer.scene;
    const ratio = window.devicePixelRatio || 1;
    const cameraPos = this.viewer.camera.position;
    const cameraXyz: [number, number, number] = [cameraPos.x, cameraPos.y, cameraPos.z];
    const now = this.viewer.clock.currentTime;
    const width = this.canvas.width / ratio;
    const height = this.canvas.height / ratio;

    ctx.save();
    ctx.scale(ratio, ratio);
    ctx.lineWidth = 1;
    ctx.font = "9px 'IBM Plex Mono', 'SFMono-Regular', Menlo, monospace";
    ctx.textBaseline = "bottom";

    const hostRect = this.canvas.parentElement?.getBoundingClientRect();
    const hostX = hostRect?.left ?? 0;
    const hostY = hostRect?.top ?? 0;

    for (const target of this.targets) {
      const entity = this.viewer.entities.getById(target.entityId);
      if (!entity || !entity.position || entity.show === false) continue;
      const position = target.anchorPosition?.() ?? entity.position.getValue(now);
      if (!position) continue;
      if (!targetFacingCamera([position.x, position.y, position.z], cameraXyz)) continue;
      const windowPosition = Cesium.SceneTransforms.worldToWindowCoordinates(scene, position);
      if (!windowPosition) continue;
      if (target.visible && !target.visible()) continue;
      const x = windowPosition.x - hostX;
      const y = windowPosition.y - hostY;
      // offscreen targets are culled outright — clamping brackets to the window
      // edge reads as broken UI, not as a tactical edge indicator
      if (x < 0 || y < 0 || x > width || y > height) continue;
      // the projection lands on the entity's anchor point, but a billboard
      // with verticalOrigin BOTTOM stands on that anchor — its visual centre
      // floats half a glyph-height above it. centre the bracket on the glyph,
      // not the ground it stands on, or the frame reads as mislocked
      let liftPx = 0;
      const billboard = entity.billboard;
      if (billboard) {
        const origin = billboard.verticalOrigin?.getValue(now);
        const glyphH = billboard.height?.getValue(now) ?? 0;
        const glyphScale = billboard.scale?.getValue(now) ?? 1;
        if (origin === Cesium.VerticalOrigin.BOTTOM) liftPx = (glyphH * glyphScale) / 2;
        else if (origin === Cesium.VerticalOrigin.TOP) liftPx = -(glyphH * glyphScale) / 2;
      }
      const cx = x;
      const cy = y - liftPx;

      // dark underpass first: over bright photogrammetry a bare cyan hairline
      // vanishes. real machine-vision overlays always carry contrast backing.
      ctx.strokeStyle = "rgba(2, 6, 8, 0.72)";
      ctx.globalAlpha = 1;
      ctx.lineWidth = 3;
      ctx.beginPath();
      for (const seg of cornerBracketSegments(cx, cy, BRACKET_SIZE_PX, BRACKET_ARM_PX)) {
        ctx.moveTo(seg.x1 + 0.5, seg.y1 + 0.5);
        ctx.lineTo(seg.x2 + 0.5, seg.y2 + 0.5);
      }
      ctx.stroke();
      ctx.strokeStyle = target.accent;
      ctx.globalAlpha = 0.92;
      ctx.lineWidth = 1;
      ctx.stroke();

      const lines = target.label();
      if (lines.length > 0) {
        const layout = tagLayout(cx, cy, BRACKET_SIZE_PX, lines);
        const upper = layout.lines.map((line) => line.toUpperCase());
        // backing plate — text over sunlit concrete is unreadable without it
        const widest = Math.max(...upper.map((line) => ctx.measureText(line).width));
        const plateX = layout.anchorX - 3;
        // bottom baseline: first line bottom at anchorY+2, each extra line
        // steps +10 — plate must cover anchorY-7 through the final line bottom
        const plateTop = layout.anchorY - 10;
        const plateBottom = layout.anchorY + 4 + (upper.length - 1) * 10;
        ctx.fillStyle = "rgba(2, 6, 8, 0.62)";
        ctx.globalAlpha = 1;
        ctx.fillRect(plateX, plateTop, widest + 8, plateBottom - plateTop);
        ctx.fillStyle = target.accent;
        ctx.globalAlpha = 0.95;
        upper.forEach((line, index) => {
          ctx.fillText(line, layout.anchorX + 1, layout.anchorY + 2 + index * 10);
        });
      }
    }
    ctx.restore();
  }
}

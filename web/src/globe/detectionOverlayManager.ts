/**
 * detectionOverlayManager.ts — draws machine-vision corner brackets over
 * tracked entities on a canvas layered above the Cesium canvas.
 *
 * Visual language adapted from bilawalsidhu/gods-eye-view (MIT) — see
 * web/THIRD_PARTY_NOTICES.md.
 */

import * as Cesium from "cesium";
import { clampToViewport, cornerBracketSegments, tagLayout, targetFacingCamera } from "./detectionOverlay";

export interface DetectionTarget {
  entityId: string;
  /** tag lines rendered beside the bracket; empty array = brackets only */
  label: () => string[];
  /** css color for the bracket strokes */
  accent: string;
}

const BRACKET_SIZE_PX = 30;
const BRACKET_ARM_PX = 9;
const HIDE_PAD_PX = 80;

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

    for (const target of this.targets) {
      const entity = this.viewer.entities.getById(target.entityId);
      if (!entity || !entity.position || entity.show === false) continue;
      const position = entity.position.getValue(now);
      if (!position) continue;
      if (!targetFacingCamera([position.x, position.y, position.z], cameraXyz)) continue;
      const windowPosition = Cesium.SceneTransforms.worldToWindowCoordinates(scene, position);
      if (!windowPosition) continue;
      const { x, y } = windowPosition;
      if (x < -HIDE_PAD_PX || y < -HIDE_PAD_PX || x > width + HIDE_PAD_PX || y > height + HIDE_PAD_PX) continue;
      const [cx, cy] = clampToViewport(x, y, width, height, BRACKET_SIZE_PX);

      ctx.strokeStyle = target.accent;
      ctx.globalAlpha = 0.92;
      ctx.beginPath();
      for (const seg of cornerBracketSegments(cx, cy, BRACKET_SIZE_PX, BRACKET_ARM_PX)) {
        ctx.moveTo(seg.x1 + 0.5, seg.y1 + 0.5);
        ctx.lineTo(seg.x2 + 0.5, seg.y2 + 0.5);
      }
      ctx.stroke();

      const lines = target.label();
      if (lines.length > 0) {
        const layout = tagLayout(cx, cy, BRACKET_SIZE_PX, lines);
        ctx.fillStyle = target.accent;
        ctx.globalAlpha = 0.95;
        layout.lines.forEach((line, index) => {
          ctx.fillText(line.toUpperCase(), layout.anchorX, layout.anchorY + 2 + index * 10);
        });
      }
    }
    ctx.restore();
  }
}

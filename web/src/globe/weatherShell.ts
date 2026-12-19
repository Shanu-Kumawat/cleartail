import { sampleScalarGrid } from "./weatherGrid";

export type ShellKind = "rain" | "cloud" | "humidity";

export interface ScalarGridView {
  rectangle: { west: number; south: number; east: number; north: number };
  width: number;
  height: number;
}

/**
 * Maps a scalar sample (mm precipitation or percent cloud cover) to
 * [r, g, b, a] bytes. Kept pure for node tests; the canvas wrapper is browser-side.
 */
export function shellColorFor(kind: ShellKind, sample: number): [number, number, number, number] {
  if (kind === "rain") {
    if (sample < 0.05) return [0, 0, 0, 0];
    const intensity = Math.min(1, sample / 6);
    const alpha = Math.round(26 + intensity * 128);
    return [110, 168, 220, alpha];
  }
  if (kind === "cloud") {
    if (sample < 8) return [0, 0, 0, 0];
    const cover = Math.min(1, sample / 100);
    const alpha = Math.round(cover * cover * 88);
    return [186, 198, 208, alpha];
  }
  // humidity — haze bloom where the air is near saturation
  if (sample < 70) return [0, 0, 0, 0];
  const saturation = Math.min(1, (sample - 70) / 30);
  const alpha = Math.round(saturation * saturation * 72);
  return [212, 214, 200, alpha];
}

/**
 * Raised shells must not end in a hard line at the rectangle edge: alpha
 * feathers to zero over the outermost `feather` share of each side.
 */
export function edgeFeatherFactor(x: number, y: number, width: number, height: number, feather = 0.09): number {
  const fx = Math.min(x + 0.5, width - x - 0.5) / (width * feather);
  const fy = Math.min(y + 0.5, height - y - 0.5) / (height * feather);
  return Math.max(0, Math.min(1, Math.min(fx, fy)));
}

export function scalarFieldToPixels(
  grid: ScalarGridView,
  values: ArrayLike<number>,
  kind: ShellKind,
  pixelsWide: number,
  pixelsHigh: number
): Uint8ClampedArray<ArrayBuffer> {
  const out = new Uint8ClampedArray(new ArrayBuffer(pixelsWide * pixelsHigh * 4));
  for (let y = 0; y < pixelsHigh; y += 1) {
    const lat = grid.rectangle.north - ((y + 0.5) / pixelsHigh) * (grid.rectangle.north - grid.rectangle.south);
    for (let x = 0; x < pixelsWide; x += 1) {
      const lon = grid.rectangle.west + ((x + 0.5) / pixelsWide) * (grid.rectangle.east - grid.rectangle.west);
      const sample = sampleScalarGrid(grid, values, lon, lat);
      const [r, g, b, a] = shellColorFor(kind, sample);
      const feather = edgeFeatherFactor(x, y, pixelsWide, pixelsHigh);
      const at = (y * pixelsWide + x) * 4;
      out[at] = r;
      out[at + 1] = g;
      out[at + 2] = b;
      out[at + 3] = Math.round(a * feather);
    }
  }
  return out;
}

export const RAIN_SHELL_HEIGHT_M = 4_200;
export const CLOUD_SHELL_HEIGHT_M = 9_500;
export const HUMIDITY_SHELL_HEIGHT_M = 2_400;

export function renderScalarGridToCanvas(
  grid: ScalarGridView,
  values: ArrayLike<number>,
  kind: ShellKind,
  pixelsWide = 160,
  pixelsHigh = 160
): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = pixelsWide;
  canvas.height = pixelsHigh;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("canvas 2d unavailable");
  const pixels = scalarFieldToPixels(grid, values, kind, pixelsWide, pixelsHigh);
  const image = new ImageData(pixels, pixelsWide, pixelsHigh);
  context.putImageData(image, 0, 0);
  // soften the nearest-neighbour grid into continuous weather
  const softened = document.createElement("canvas");
  softened.width = pixelsWide;
  softened.height = pixelsHigh;
  const softContext = softened.getContext("2d");
  if (!softContext) return canvas;
  softContext.filter = "blur(3px)";
  softContext.drawImage(canvas, 0, 0);
  return softened;
}

/**
 * photorealisticTiles.ts — Google's photorealistic 3d tiles: real terminals,
 * towers, and airfield geometry as photogrammetry mesh. This is the same
 * tileset gods-eye-view builds on — the airports look real because they ARE
 * real captured geometry, not modeled.
 *
 * Entirely optional: without a key the app keeps the darkened flat imagery
 * base and nothing breaks. Key lives in web/.env.local (gitignored) as
 * VITE_GOOGLE_MAPS_KEY. Google requires attribution — Cesium carries the
 * tileset credit into the credit container automatically.
 *
 * Failure is silent by design: a demo must never white-screen because a
 * third-party tile service hiccuped — the arcgis base already carries the look.
 */

import * as Cesium from "cesium";

export function googleMapsKey(): string | null {
  // import.meta.env is vite-injected — undefined under bare-node test runners
  const key = (import.meta as unknown as { env?: Record<string, string | undefined> }).env?.VITE_GOOGLE_MAPS_KEY;
  return key && key.trim() ? key.trim() : null;
}

export async function addPhotorealisticTiles(
  viewer: Cesium.Viewer,
  isDisposed: () => boolean
): Promise<Cesium.Cesium3DTileset | null> {
  const key = googleMapsKey();
  if (!key) return null;
  try {
    // streaming behaviour lifted from gods-eye-view's google3d.js: prefetch
    // tiles along camera flights so transitions never dissolve into blur,
    // foveated refinement so detail concentrates where the view actually
    // centres (this is what makes optical zoom "resharpen"), and dynamic
    // screen-space error so density adapts instead of capping early.
    const tileset = await Cesium.createGooglePhotorealistic3DTileset(
      { key },
      {
        preloadFlightDestinations: true,
        foveatedScreenSpaceError: true,
        foveatedConeSize: 0.35,
        foveatedTimeDelay: 0.15,
        dynamicScreenSpaceError: true,
        // generous but bounded: deep zoom refinement evicts detail when the
        // cache is tight, which reads as permanent blur. the m2 demo machine
        // carries this comfortably; browsers cap what they must.
        cacheBytes: 512 * 1024 * 1024,
        maximumCacheOverflowBytes: 1024 * 1024 * 1024,
      }
    );
    if (isDisposed()) return null;
    // the mesh starts hidden: the zoomed-out planet keeps its dark theatre
    // imagery — photorealism is for airfields, not for the worldview. the ops
    // tower flips it live; hiding also stops streaming, so the planet costs
    // nothing while it wears the dark look
    tileset.show = false;
    viewer.scene.primitives.add(tileset);
    return tileset;
  } catch {
    return null;
  }
}

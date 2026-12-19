export interface GlobeCameraFocus {
  lon: number;
  lat: number;
  heightM: number;
}

export function cameraFocusForViewport(widthPx: number): GlobeCameraFocus {
  if (widthPx <= 680) {
    return {
      lon: 77.2,
      lat: 10,
      heightM: 6_200_000,
    };
  }
  const lon = widthPx < 900 ? 70 : widthPx < 1280 ? 74.5 : 77.2;
  return {
    lon,
    lat: 21.1,
    heightM: 5_250_000,
  };
}

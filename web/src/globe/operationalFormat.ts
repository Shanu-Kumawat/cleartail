export function formatVisibility(visibilityM: number): string {
  if (visibilityM >= 1000) return `${(visibilityM / 1000).toFixed(1)} km`;
  return `${visibilityM} m`;
}

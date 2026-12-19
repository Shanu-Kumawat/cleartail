export function adjacentAirportIcao(
  orderedIcaos: string[],
  currentIcao: string,
  direction: 1 | -1
): string | undefined {
  if (orderedIcaos.length === 0) return undefined;
  const currentIndex = orderedIcaos.indexOf(currentIcao);
  if (currentIndex < 0) return orderedIcaos[0];
  return orderedIcaos[(currentIndex + direction + orderedIcaos.length) % orderedIcaos.length];
}

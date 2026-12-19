# Third-Party Notices

## God's Eye View — wind streamline rendering

`web/src/globe/windStreamlines.ts` and `web/src/globe/windRenderer.ts` are
adapted from [God's Eye View](https://github.com/bilawalsidhu/gods-eye-view):

> MIT License — Copyright (c) 2026 Bilawal Sidhu
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in
> all copies or substantial portions of the Software.

Adapted for TypeScript and ClearTail's India-bounded grid: the streamline
integration math, the flowing-highlight GLSL material, the per-instance seed
batch-table technique and the far-hemisphere facing mask are the original
author's design. The India shell layers, weather grid fetching, fog rendering
and everything else in this repository are ClearTail's own work.

## Data sources

- **Open-Meteo** (CC BY 4.0, attribution required): live forecast and ERA5
  archive weather grids — wind, precipitation, cloud cover.
  Data served by [open-meteo.com](https://open-meteo.com); archive data is
  Copernicus ERA5 reanalysis.
- **OurAirports** (public domain): context airport identities and positions.
- **IEM/ASOS archived METARs**: replay weather timelines.
- **adsb.lol** (ODbL 1.0): whole-sky ADS-B archives used for rotation
  reconstruction — attribution and share-alike apply to derived datasets.

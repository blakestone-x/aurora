# Aurora Design Direction

**Direction:** *instrument panel in a dark hangar.* The 3D viewport is the
hero; every panel around it is thin, quiet chrome. The interface itself is
near monochrome: **the dominant color on screen is live LED state**, so the
fan wall's light show is also the UI's palette. Chrome stays grayscale except
one accent for interactive states and three status colors (ok/warn/bad) for
hardware health. When the show is off, the app looks like a blueprint; when
it runs, it looks like the case.

## Rules

- **CSS strategy:** one stylesheet, CSS custom properties, CSS grid shell
  (240px left rail + `1fr` viewport + 300px right rail). No framework, no
  utility classes.
- **Color:** background `#08090c`, panel `#0e1116`, line `#262e3a`
  (hairline `#1c222c`), text `#b3bdcb` / high `#e2e8f0` / dim `#6b7686`.
  One accent `#55e6c8` for interactive states ONLY (hover, active effect,
  focused slider), never decorative. Status colors `#3ddc97` / `#f0b429` /
  `#f2555a` are reserved for hardware health.
- **Type:** labels `system-ui`; every number, slot name, and LED id in
  `ui-monospace`. Uppercase 11px letterspaced section headers.
- **Signature micro-interaction:** clicking a fan disc in 3D fires hardware
  identify. The physical fan blinks (LED0 red / LED1 green) while its card
  in the rail pulses on the same clock. Screen and case move together.
- **Memorable element:** live LED spheres glow with additive halos in the
  viewport, an accurate, always-on digital twin of the case.
- **No:** purple-blue gradients, glassmorphism, card shadows on cards,
  rounded-2xl-everything, emoji headers.

## Creative license

These rules guard against slop, not ambition. Break any rule above when
the result is clearly stronger. Rule-breaks in the current build:
additive LED halos, depth-faded blueprint grid, chrome-free show mode
(F), hover ghost-previews of effects.

# Aurora — Design Direction

**Direction:** *instrument panel in a dark hangar.* The 3D viewport is the
hero; every panel around it is thin, quiet chrome. The interface itself is
strictly monochrome — **the only color on screen is live LED state**, so the
fan wall's light show is also the UI's palette. When the show is off, the app
looks like a blueprint; when it runs, it looks like the case.

## Rules

- **CSS strategy:** one stylesheet, CSS custom properties, CSS grid shell
  (viewport `1fr` + 300px right rail). No framework, no utility classes.
- **Color:** background `#0b0e13`, panel `#11151c`, line `#232a35`,
  text `#c8d2dd` / dim `#6b7686`. One accent `#55e6c8` for interactive
  states ONLY (hover, active effect, focused slider). Never decorative.
- **Type:** labels `system-ui`; every number, slot name, and LED id in
  `ui-monospace`. Uppercase 11px letterspaced section headers.
- **Signature micro-interaction:** clicking a fan disc in 3D fires hardware
  identify — the physical fan blinks (LED0 red / LED1 green) while its card
  in the rail pulses on the same clock. Screen and case move together.
- **Memorable element:** live LED spheres glow with additive halos in the
  viewport — an accurate, always-on digital twin of the case.
- **No:** purple-blue gradients, glassmorphism, card shadows on cards,
  rounded-2xl-everything, emoji headers. Slop test applies at every pass.

## Creative license

These rules guard against slop, not ambition. The owner explicitly
invites next-gen, experimental UI — break any rule above when the
result is clearly stronger. Current elevation list: additive LED halos, depth-faded
blueprint grid, chrome-free show mode (F), hover ghost-previews of effects.

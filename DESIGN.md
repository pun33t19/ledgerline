# Design: Ledgerline Lab

The locked system for the Lab UI (`web/`). Every Hallmark run reads this first, and every screen shares it. Change it on purpose; the file is the rule.

## System
- Genre: modern-minimal
- Shape: app screens (the Lab, a run, coverage, policy), inside one app bar
- Theme: Console, in two colourways: graphite (dark) and paper (light), switched by `data-theme` on `<html>`
- Axes: dark/grotesk-sans/chromatic-amber · posture: restrained

## Meaning of colour
Colour only ever carries meaning. Never swap these.
- **Accent (amber):** you. The primary action, the current selection (nav, tab, switch on), your own edits in the tamper demo, a verdict that waits for a person.
- **Cool (blue):** Ledgerline, the instrument. Its decisions, its checks, the rules that decided a call.
- **Ok / bad (green / red):** safe / the attacker got something. Status only; never decoration, never syntax colouring.
- In code the project's own names are aliases of these roles: `loss` = bad, `safe` = ok, `guard` = cool.

## Tokens
`web/src/tokens.css` (from Hallmark's scaffold) is the source of truth for the dark colourway and the scales; `web/src/index.css` holds the light colourway and the components. The roles:
```css
:root {
  --color-paper: oklch(17% 0.008 250);  --color-paper-2: oklch(21% 0.009 250);  --color-paper-3: oklch(13.5% 0.007 250);
  --color-ink: oklch(95% 0.005 250);  --color-ink-2: oklch(83% 0.008 250);  --color-muted: oklch(71% 0.01 250);
  --color-rule: oklch(31% 0.01 250);  --color-rule-2: oklch(42% 0.012 250);
  --color-accent: oklch(82% 0.15 80);  --color-accent-ink: oklch(18% 0.04 75);  --color-focus: oklch(82% 0.15 80);
  --color-cool: oklch(77% 0.12 245);  --color-ok: oklch(76% 0.15 150);  --color-bad: oklch(70% 0.17 25);
  --font-display: "Host Grotesk", ui-sans-serif, system-ui, sans-serif;  --font-body: var(--font-display);
  --font-outlier: "Atkinson Hyperlegible Mono", ui-monospace, monospace;
  --radius-card: 10px;  --radius-pill: 6px;  --rule-hair: 1px;  --shadow-card: none;
}
```
Light (`:root[data-theme="light"]`): paper oklch(97.6% 0.006 85), ink oklch(19% 0.01 60), accent oklch(52% 0.13 70), cool oklch(50% 0.14 250); every text pair is 4.5:1 or better in both modes.
Fonts are bundled (`@fontsource`), never loaded from a CDN: the UI's CSP allows only its own origin.

## Type
- Host Grotesk 400 and 500 only. Page titles 500 at `--text-display`, tracking -0.03em; section heads at `--text-section`.
- Atkinson Hyperlegible Mono (`.measured`) only for what the system wrote: hashes, timings, sequence numbers, ids, JSON, tool names. Never a label, a head, a control or a sentence of explanation.
- Labels, table heads and chips: the body face, a step smaller, sentence case, untracked.

## Surfaces
- Three steps, no shadow, no glass, no glow: the ground (`paper`), a panel one step up (`paper-2`, a 1px `rule` edge, 10px radius), the deepest step (`paper-3`) for code, logs, inputs and the attack map's floor.
- Panels that sit together are one surface cut with 1px seams (`.panels`). Never a card inside a card.
- Tables are full width with horizontal rules only.

## Controls
- `.btn`: 36px, 6px radius, 1px `rule-2` outline on `paper-2`, a 44px hit target, eight states.
- `.btn-primary`: amber fill with `accent-ink`. One per screen.
- `.chip`: state only, 4px radius, tinted by meaning (`chip-ok`, `chip-bad`, `chip-cool`, `chip-accent`).
- `.field`: inputs on `paper-3` with a `muted` edge (3:1), focus as an inset outline.

## Motion
- Character: still. State changes only, 120 to 220ms on `--ease-out`; the attack map's playback of real events is the one moving thing.
- No reveal on load, no loop: the Lab's intro map plays once and offers a replay.
- Under reduced motion everything ends at once.

## Signature
The ledger as an audit trail: entries on one hairline spine inside one panel, sequence numbers and hashes in the measured face, Ledgerline's verdicts in cool, your edits in amber, a break in red at the exact entry.

## Exports
`web/src/tokens.css` in this project (Tailwind v4 `@theme static`, so every token is a utility: `bg-paper-2`, `text-muted`, `border-rule`).

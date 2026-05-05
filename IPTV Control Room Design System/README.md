# IPTV Control Room — Design System

A self-contained design system for the **IPTV Workspace** project — a local-first
toolchain for discovering, validating, and playing IPTV streams. The product is
operator-facing: it looks and feels like a broadcast control room, not a
consumer streaming app.

There are **two distinct visual surfaces** that share fundamentals (typography,
spacing, motion) but diverge sharply on color and tone:

| Surface          | Where                                                     | Identity                                    | Accent                          |
| ---------------- | --------------------------------------------------------- | ------------------------------------------- | ------------------------------- |
| **IPTV Studio**  | Electron desktop app (`app/`)                             | Living-room media browser, "Netflix-y" rows | Violet `#7C3AED` over `#07070D` |
| **Control Room** | Python web UI (`src/webui/`) + Tk GUI (`src/iptv_gui.py`) | Broadcast desk, operator console            | Amber `#FF9557` over `#0b0e14`  |

Both are dark-only. Both target a single power user, not a mass audience.

## Sources used to build this system

This design system was reverse-engineered from a working codebase. The sources:

- **Codebase mount**: `iptv/` — Python pipeline + Electron app + web UI
  - `iptv/app/` — Electron + Vite + React + Tailwind ("IPTV Studio")
  - `iptv/app/tailwind.config.ts` — primary token source for the violet surface
  - `iptv/app/src/renderer/src/index.css` — component primitives (`.btn-violet`, `.quality-badge`, etc.)
  - `iptv/app/src/renderer/src/components/` — 9 React components (Hero, Sidebar, ChannelCard, VideoPlayer, SearchOverlay, …)
  - `iptv/src/webui/styles.css` — primary token source for the amber surface (899 lines, fully token-driven)
  - `iptv/src/webui/index.html` — control room shell layout
  - `iptv/src/iptv_gui.py` — Tk desktop launcher (matches webui palette)
  - `iptv/assets/iptv-control-room.svg` — official mark
  - `iptv/CLAUDE.md`, `iptv/README.md` — copy + tone reference (Brazilian Portuguese)

No Figma was supplied. No external brand guidelines. The codebase is the
source of truth.

## Index — what's in this folder

```
README.md                     ← you are here
SKILL.md                      ← Agent SKill manifest (cross-compatible w/ Claude Code)
colors_and_type.css           ← canonical CSS variables for both surfaces
assets/                       ← logos, icon SVGs (copy from here, do not redraw)
preview/                      ← per-token / per-component preview cards
ui_kits/
  iptv-app/                   ← React (JSX) recreations of the Electron app
    index.html                ← interactive demo (browse → play)
    Sidebar.jsx, ChannelCard.jsx, Hero.jsx, …
  iptv-webui/                 ← React recreations of the Control Room
    index.html                ← interactive demo (filter → select → play)
    TopBar.jsx, Hero.jsx, FilterPanel.jsx, EntryList.jsx, Player.jsx, …
```

---

## CONTENT FUNDAMENTALS

The product copy is in **Brazilian Portuguese**. Every translated string in the
code is in `pt-BR`; English appears only in commit messages and code comments.
When generating new copy for this brand, default to Brazilian Portuguese.

### Voice

- **Operational, not marketing.** Every line is task-oriented. There is no
  "Welcome!" or "Get started." Buttons say what they do: `Assistir` (Watch),
  `Limpar filtros` (Clear filters), `Abrir functional.m3u`, `Reabrir no mpv`.
- **You-implicit.** The tool addresses the operator in the imperative ("Selecione
  um canal", "Digite para buscar"). It rarely uses second person directly. There
  is no "we" — the tool is invisible.
- **Broadcast vocabulary.** Words like _biblioteca_ (library), _fonte_ (source),
  _recorte_ (slice), _sinal_ (signal), _seleção viva_ (live selection),
  _playback_, _stream_, _master_, _functional_, _manifest_. The user is operating
  a broadcast desk, and the copy reinforces that.
- **Telegraphic when status.** Pulse readouts are short and code-like:
  `online · /home/bitter/iptv · atualizado em 12:42`.

### Tone examples (verbatim from the codebase)

| Surface                    | String                                                                                                                                                                        |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Hero h1 (webui)            | "Controle de sinal. Playback imediato."                                                                                                                                       |
| Hero lede (webui)          | "A biblioteca ativa usa **normalized.m3u** como base, cruza sinais de fetch, validação e perfis, e entrega uma sala de controle local para busca, triagem e playback rápido." |
| Empty state (webui)        | "Selecione um canal — o player tenta o browser primeiro, com fallback para mpv se o stream bloquear CORS."                                                                    |
| Error (app)                | "Servidor IPTV indisponível. Verifique se o backend está rodando na porta 8472."                                                                                              |
| Sidebar header (app)       | "IPTV Studio · ● ONLINE"                                                                                                                                                      |
| Search placeholder (webui) | "globo, sport -xxx, source:br-pluto, group:news, language:portuguese, country:br"                                                                                             |

### Casing and punctuation

- **Eyebrows / micro-labels** are `UPPERCASE` with wide tracking (`0.14em–0.22em`):
  `BROADCAST CONTROL ROOM`, `PESSOAL`, `CATEGORIAS`, `TOCANDO`.
- **Headings** use sentence-case in Portuguese (only the first word and proper
  nouns capitalized): "Controle de sinal", "Filtro e recorte", "Biblioteca viva".
- **Buttons** are sentence-case verbs: `Assistir`, `Limpar filtros`,
  `Abrir functional.m3u`. Never all-caps.
- **Periods on full sentences only.** Bullet/label strings are unpunctuated.
- **Code-y values are wrapped in `<code>` chips**: paths, ports (`:8472`),
  filenames (`functional.m3u`), profile names. Always monospace.

### Emoji

Emoji **are** used, but sparingly and as glyph-style icons, not decoration.
Inside the Electron sidebar, single-character emoji or Unicode glyphs label
each category: `⚽`, `🎬`, `🎠`, `🎵`, `✝`, `🌎`, `🇧🇷`, `🌐`, `▤`, `✦`, `♥`, `◷`.
The webui uses zero emoji — its label vocabulary is Unicode arrows, dots, and
chip text. Treat emoji as **app-surface only**, and only at sidebar/category
density (one per item, never inline in body copy).

### Vibe

If you imagine the operator: it's a single person at 11pm running validation
sweeps over a self-hosted IPTV library while the dashboard auto-refreshes.
The tool is friendly to that person — terse, predictable, code-aware — and
indifferent to anyone else. Lean into competence and quietness, not delight.

---

## VISUAL FOUNDATIONS

### Color

Two parallel palettes share the same neutral ink scale and status colors.

**Surface A — iptv-app ("IPTV Studio")**

- Canvas: near-black `#07070D` → elevated `#131328` → card `#0F0F22`
- Accent: violet, anchored at `#7C3AED` (`violet-600`); hover at `violet-500`,
  glow at `rgba(124,58,237,0.35)`
- Live/now-playing accent: emerald `#10B981` (used as a _secondary_ signal,
  never primary)

**Surface B — iptv-webui ("Control Room")**

- Canvas: indigo-black `#0b0e14` with subtle radial amber glow top-left
- Panels: layered `#131a29` → `#1a2235` → `#212b42`
- Accent: warm broadcast amber `#FF9557` → `#FF7A2A`, against signal-yellow
  `#FFD66A` for highlights
- Status: emerald `#4ade80`, amber-warn `#f4c261`, red `#ef4444`

**Status colors are shared across both surfaces.** Pills (`.pill-good`,
`.pill-bad`, `.pill-warn`) use `rgba(color, 0.12)` fill + `rgba(color, 0.30)`
border + solid color text.

### Type

- **Display**: `Chivo` 700/800, used for h1/h2, brand mark, and big stat
  numbers in the webui. Heavy negative tracking (`-0.025em` to `-0.03em`).
- **Body**: `Inter` 400/500/600/700 for everything else.
- **Mono**: `JetBrains Mono` for paths, ports, codes, kbd chips, profile slugs.
- Eyebrows and small labels are uppercase Inter at 10–11px with very wide
  tracking (`0.14em` to `0.22em`).

The Electron app uses `Inter` for both display and body — it doesn't ship Chivo.
The web UI loads Chivo + Inter + JetBrains Mono from Google Fonts. Keep that
asymmetry.

### Spacing

Tailwind defaults on the app side; CSS variables on the webui side. Both round
to a **4px grid** with frequent fractional sizes (`6px`, `9px`, `10.5px`) for
small chips and badges. Component padding clusters around `10px–14px`. Section
gutters are fluid: `clamp(12px, 1.8vw, 22px)`.

### Backgrounds

- **No real photography.** No marketing imagery. Channel logos are the only
  external imagery — proxied via the local backend, with an initials fallback.
- **Subtle texture**: the webui paints a 44px x 44px white-grid overlay at
  `1.5% alpha`, masked out toward the bottom — it reads as a faint tech-grid,
  not a pattern.
- **Radial accent glows** at canvas corners (top-left amber, top-right
  signal-yellow on webui; bottom-left violet on the app hero).
- **Channel-logo blur backdrop** on the Hero — same logo blown up, blurred,
  20% opacity, with a horizontal-gradient curtain on top.

### Animation

- **Easing**: `cubic-bezier(0.16, 1, 0.3, 1)` ("emphasized") for panel entries
  and slide-ups; `ease-out` for everything else.
- **Durations**: 140ms for hover, 200ms for state changes, 300ms for fades,
  ~520ms for panel-in transitions.
- **Named keyframes**: `fadeIn`, `slideUp` (16px → 0), `scaleIn` (0.95 → 1),
  `shimmer` (skeleton loaders), `pulseViolet` (live indicator).
- Spinners are `0.75s linear infinite` border-rotation.
- `prefers-reduced-motion` disables all transitions and animations on webui.

### Hover & Press

- **Hover (cards)**: `translateY(-1px)` lift + border becomes accent color +
  shadow grows. Card hover on the app is `scale(1.04) translateY(-6px)` with
  a hover overlay over the logo.
- **Hover (buttons/chips)**: border becomes accent, background gets a
  `rgba(accent, 0.06–0.10)` wash.
- **Active/press**: webui buttons just go to a darker accent
  (`accent-strong`); the app uses `bg-violet-700`. No transform on press.
- **Focus**: `box-shadow: 0 0 0 3px rgba(accent, 0.18)` ring outside borders.

### Borders

- All borders are 1px. Card and panel borders are _colored_ — not gray —
  using `rgba(accent, 0.10)` to `rgba(accent, 0.40)`. Lighter borders read
  as "tinted dividers" rather than rigid frames.
- Active rows on the webui get an _inset_ left bar:
  `box-shadow: inset 3px 0 0 var(--accent)`.

### Shadow system

Two layers: **flat shadow** (drop, for elevation) and **glow** (colored,
for accent emphasis).

- `shadow-card`: `0 4px 24px rgba(0,0,0,0.6)` — default card lift
- `shadow-card-hover`: `0 8px 40px rgba(0,0,0,0.8)` — hover state
- `shadow-violet`: `0 0 20px rgba(124,58,237,0.4)` — accent glow
- `shadow-tight` (webui): `0 10px 28px rgba(0,0,0,0.35)` — panels
- `shadow` (webui): `0 24px 80px rgba(0,0,0,0.45)` — hero

### Capsules vs gradients (protection)

The webui uses **chip pills** (1px line, `rgba(255,255,255,0.04)` fill,
border-radius: 999px) to protect text on busy backgrounds. The app uses
**translucent gradient overlays** instead — `linear-gradient(0deg, rgba(7,7,13,0.95) 0%, transparent 100%)` —
to fade content into the canvas at card edges and hero bottoms.

### Layout rules

- **Sidebar is fixed** at 224px (app, `w-56`) or 270–320px (webui).
- **Sticky panels**: webui's left filter panel is `position: sticky; top: 16px;`.
- **Hero height**: 320–384px on the app (`h-80 md:h-96`), 240px on the webui.
- **Channel rows**: `gap: 16px`, scroll-snapping rows of cards `w-44` (~176px).
- **Container**: `min(1760px, calc(100vw - 32–48px))`, gutters fluid.
- The webui responsive collapses to single-column at 1100px; mobile at 720px.

### Transparency & blur

- `backdrop-filter: blur(16px)` on the `.glass` utility (app overlays, header).
- Search overlay: full-viewport `bg-bg-base/95 backdrop-blur-md`.
- Player chrome: `bg-bg-surface/80 backdrop-blur-md` strip.
- Webui doesn't use blur — it's all opaque panels.

### Imagery vibe

There **is no photography** in this brand. Channel logos are functional
assets, not stylized. The only "image" is the SVG control-room mark
(`assets/iptv-control-room.svg`) — flat, geometric, amber-on-dark. If a
mock needs an image, prefer the SVG mark, channel-logo style placeholders,
or pure CSS gradients. Treat photographs as out-of-brand.

### Corner radii

| Token           | Value | Used for                          |
| --------------- | ----- | --------------------------------- |
| `--radius-sm`   | 9px   | Inline chips, small badges        |
| `--radius-md`   | 12px  | Inputs, list rows, mini cards     |
| `--radius-lg`   | 16px  | Panels, primary cards             |
| `--radius-xl`   | 22px  | Hero, top-level containers        |
| `--radius-pill` | 999px | Buttons, chips, profile selectors |

The app uses Tailwind's `rounded-lg` (8px) and `rounded-xl` (12px) more
frequently — its scale is one notch tighter than the webui's.

### What a card looks like

**App card (`ChannelCard.tsx`):**

- 176px wide, content-driven height
- `rounded-xl` (12px), `bg-bg-card` (`#0F0F22`)
- `border-transparent` at rest, `border-violet-500/50` on hover
- `shadow-card` at rest, `shadow-card-hover` on hover, plus `scale(1.04) translateY(-6px)`
- Logo area: 112px tall, `bg-bg-elevated`, with darken overlay + play button on hover
- Quality badge top-left, favorite ♥/♡ top-right
- 2-line title + 1-line group, then a hover-only action bar at bottom

**Webui list row (`.entry`):**

- Full-width grid `44px | 1fr`, padding `10px 12px`
- 1px `var(--line)` border, 12px radius
- Hover: `translateY(-1px)`, border becomes accent
- Active: gradient fill + `inset 3px 0 0 var(--accent)` left rail

---

## ICONOGRAPHY

The IPTV Control Room project is **icon-light**. There is no icon font, no
shipped SVG sprite, no Lucide/Heroicons import. Iconography is a deliberate
mix of:

1. **Unicode glyphs** — `▶` play, `‹ ›` carousel arrows, `✕` close, `⚠`
   warning, `◎` empty state, `✓` check, `▤` list, `✦` star, `♥`/`♡`
   favorite filled/empty, `◷` clock/recent, `⊡`/`⊞` fullscreen, `⧉`
   external/mpv. These are styled by font + color, never replaced.
2. **Single emoji** — only inside the Electron sidebar's category list
   (`⚽` esportes, `🎬` filmes, `🎠` infantil, `🎵` música, `✝` religiosos,
   `🌎` latam, `🇧🇷` portugues, `🌐` internacional, `📡` notícias).
3. **Inline SVG, hand-rolled** — only the brand mark
   (`assets/iptv-control-room.svg`) and a CSS-shape-built triangle
   (`brand .mark::before` in webui) form the play-glyph in the corner.
4. **Channel logos** — external bitmap/SVG fetched from M3U `tvg-logo`
   attributes, proxied through `/api/logo-proxy`. Initials fallback in a
   gradient (one of 8 hashed gradients).

### Rules for new iconography

- **Prefer Unicode** for utility icons (close, play, arrows). It matches the
  existing system, costs nothing, and renders in any font stack.
- **Use one emoji per item, never inline**, and only on app sidebar nav
  rows. Don't seed emoji in body copy, headings, or buttons.
- **No new icon library** unless asked. If you must, **Lucide** (stroke
  1.5–2px, rounded join) is the closest match to the broadcast-mark
  geometry. Tabler is acceptable. Heroicons reads slightly too "consumer".
- **Logos**: copy `assets/iptv-control-room.svg` for the brand mark.
  Channel logos are out-of-system — render them as dark-bg + `object-contain`
  - lazy-load + initials fallback.

---

## CAVEATS

- The source `iptv/` mount became unavailable mid-build, so the second half
  of this design system (UI kits, preview cards) was assembled from token
  values, layout structures, copy strings, and component primitives already
  captured in earlier exploration. Hex values, type metrics, spacing and
  motion tokens are exact; specific component HTML/JSX in the kits is
  faithful in spirit but is a clean re-implementation, not a 1:1 port.
- No Figma was provided. The codebase was the only source of truth.
- Both surfaces are dark-only — no light theme exists or is planned.
- The Electron app does not ship Chivo or JetBrains Mono; keep display +
  mono usage to the webui surface unless explicitly asked otherwise.
- See `SKILL.md` for the agent-facing skill manifest.

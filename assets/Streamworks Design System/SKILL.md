# Streamworks — Design System Skill

A self-contained design system for the **Streamworks** project, an
operator-facing local toolchain for IPTV stream discovery, validation and
playback.

## When to use this skill

Invoke this skill when the user asks for design or implementation work
related to:

- The **Streamworks** Electron desktop app (violet broadcast theme)
- The **Streamworks** local web UI / Tk launcher (violet broadcast desk)
- New screens, components, or copy that should match either surface
- Brazilian-Portuguese operator-tool copywriting in this style
- Any extension of either visual system (new statuses, badges, panels, etc.)

## Reading order

1. **`README.md`** — the canonical brief. Covers content fundamentals (voice,
   tone, casing, emoji policy), visual foundations (color, type, spacing,
   motion, hover/press, shadows, layout), and iconography rules. Do not skip.
2. **`colors_and_type.css`** — every token used by either surface. Two
   scopes: `.surface-app` for the Electron violet theme, `.surface-webui` for
   the Streamworks operations surface. Shared `:root` carries type, motion, status
   colors. Import this file for ANY new design.
3. **`preview/`** — one HTML card per token group / component. Browse these
   to see the system rendered before you build anything new.
4. **`ui_kits/`** — two reference implementations:
   - `ui_kits/iptv-app/index.html` — the violet, Netflix-style media browser
   - `ui_kits/iptv-webui/index.html` — the violet, multi-panel control desk

## How to extend the system

- **Pick a surface first.** A design is either app media-browser or webui/GUI
  operations. Both use the Streamworks violet-on-dark identity; don't introduce
  a separate warm/amber brand surface.
- If the user requests a component intended for both surfaces, provide
  agnostic HTML structures and explicitly tag which `.surface-app` or
  `.surface-webui` CSS classes must be applied to adapt it.
- **Use existing tokens.** Compose from `--bg-*`, `--ink-*`, `--violet-*`,
  `--amber-*` legacy accent aliases, `--good`/`--warn`/`--bad`, plus the semantic aliases (`--fg`,
  `--accent`, `--border`). Strictly use existing tokens. Never introduce a
  new hex code; if a specific color is missing, select the closest alternative
  from the provided scales.
- **Match copy voice.** Operator-imperative, Brazilian Portuguese, sentence
  case, code chips for paths/ports/filenames, no marketing language, no
  emoji in body copy. See README's **Voice** section.
- **Mirror existing components.** Hover states, focus rings, badge shapes
  and shadow patterns are documented in `preview/`. Copy the token usage —
  don't re-derive it from screenshots.
- **Iconography is Unicode-first.** Reach for glyphs (`▶ ‹ › ✕ ✦ ♥ ◷`)
  before adding an icon library. Sidebar emoji are app-only and one-per-item.

## Caveats

- **No photography in this brand.** Channel logos are functional artifacts
  only; the brand mark (`assets/streamworks.svg`) is the sole shipped
  illustration. If a layout calls for an image, prefer a CSS gradient,
  initial-letter monogram, or the brand mark.
- The Electron app side ships only `Inter`. Chivo and JetBrains Mono are
  webui-only — keep that asymmetry unless the user explicitly opts in.
- Both surfaces are dark-only by design. If the user requests a light mode,
  politely decline and remind them that the system only supports dark mode.
- Source codebase was Brazilian Portuguese; keep new copy in `pt-BR`
  unless the user requests another language.

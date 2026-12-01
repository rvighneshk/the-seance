---
inclusion: fileMatch
fileMatchPattern: "frontend/**"
---
# Design System: Candlelit Graveyard

Spooky styling must **enhance function**, never hide it. Real technical output stays readable.

## Tokens (define as CSS variables on `:root`)
```css
:root {
  --bg: #0e0b12;          /* night */
  --surface: #17121d;     /* tombstone */
  --surface-2: #211a29;
  --text: #e8dcc3;        /* parchment */
  --text-muted: #a89c8c;
  --accent: #f2a65a;      /* candle amber */
  --danger: #e4572e;      /* ember: death, failures */
  --alive: #8fd3c0;       /* ghost green: success, resurrection */
  --radius: 10px;
  --font-display: "Cinzel", Georgia, serif;
  --font-body: system-ui, -apple-system, "Segoe UI", sans-serif;
  --font-mono: "JetBrains Mono", ui-monospace, Menlo, monospace;
}
```

## Rules
- Dark theme only. Body text contrast at least WCAG AA against its background.
- Headings use `--font-display`; logs and code use `--font-mono`; everything else `--font-body`.
- Semantic color: `--danger` for failing steps, `--accent` for in-progress, `--alive` for fixed/success.
- The **Ritual log is the hero component**: streamed lines, flavor text in muted italic with the real command/output beneath it in mono.
- Motion: subtle flicker, fog, and ember particles. **Respect `prefers-reduced-motion`** (disable animation, keep content).
- Mobile-first layout; the live preview and before/after view must work at 375px wide.
- Accessibility: keyboard-navigable, visible focus rings, ARIA labels on streaming regions (`aria-live="polite"`), alt text on certificate imagery.
- No copyrighted fonts, images, or audio. Use open-licensed assets and credit them.

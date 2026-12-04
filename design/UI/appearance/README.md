# Appearance

The look every page shares, defined once in [static/CSS/common.css](../../../static/CSS/common.css);
each page adds only its own layout in its own stylesheet.

- **Plain and quiet.** System fonts (`system-ui`, a monospace stack for logs), 15 px text, one
  accent colour, thin grey lines between areas, 6 px corners. No icon set or web font: nothing
  is downloaded.
- **Light or dark** follows the system setting (`prefers-color-scheme`); every colour is a CSS
  variable with a light and a dark value.
- **Colours with a meaning:** `--accent` (links, focus, the current page, a running run),
  `--ok` (done), `--warn` (cancelled, needs a look), `--bad` (failed, stopped, timed out). The
  word is always shown with the colour, never the colour alone.
- **Header:** the app's name (links home) and one link per page; the current page is underlined
  and marked `aria-current="page"`.
- **Buttons:** one style, a border that takes the accent on hover; a visible focus ring on
  every control for keyboard use.
- **Layout:** panels on the page background; wide screens put lists on the left and the chosen
  item on the right, narrow screens stack them.

Pages so far: [Console](../flow/README.md) (runs on the left; the chosen run's events on the
right, readable or raw).

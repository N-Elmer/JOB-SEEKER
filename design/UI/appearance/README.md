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

- **Forms (Settings):** one panel per topic, each saved on its own with its button at the bottom
  right; the browser's own inputs (number, time, checkbox, radio), with limits on the input so
  mistakes show before saving; a status line at the top says what was saved or why not.
- **Icon:** [static/icons/job-seeker.svg](../../../static/icons/job-seeker.svg), a briefcase
  with a magnifying glass in the accent blue; the same file is the tray icon, the page's favicon
  and the autostart entry's icon.

Pages so far: [Console](../flow/README.md) (runs on the left; the chosen run's events on the
right, readable or raw), Settings and Profile (one column of panels; Profile's numbered panels are
the onboarding steps, and its repeated rows, searches and answers, are separated by thin lines)), and
Companies (the add form in a panel, then one panel per watched company with its feed in muted
text, its buttons on the first line, and its last read as a scrolling list of linked job titles;
errors in the error colour), and the Inbox (a search panel, then a row of tab buttons, the chosen
one outlined in the accent colour, each with its count; one panel per job: the linked title with
the score in bold on the right, company and place in muted text, reasons and gaps as short lists,
flags in the warning colour, the source credit last in muted text, and a Review link), and the
Review page (the title and a muted line under it, the decision panel, then three panels side by
side on a wide window and stacked on a narrow one: the job's text in a scrolling block, To check
with short headings, and the CV and letter with tabs like the Inbox's; a suggestion shows its
checkbox on the left, its old text struck through in muted text, the new in a text box, its
reason in muted text and its flags in the warning colour; the PDFs fill their panel on a white
page).

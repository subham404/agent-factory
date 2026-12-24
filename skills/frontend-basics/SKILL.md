---
name: frontend-basics
description: Conventions for small browser front ends built and tested in the offline Podman sandbox (plain HTML, CSS and JavaScript, headless Chromium tests).
---

## Scope: browser only, no backend

- A browser app is static files in `src/`, served in tests by `python -m http.server`. Do not add a server, API, Node backend or `skills/backend-basics` conventions unless the goal explicitly needs one (an API, data shared between users or devices, server-side secrets) or asks for a backend.
- Keep data in the page; if it must survive a reload, use `localStorage`.

## Constraints of this sandbox

- No network at build or test time: no npm install, no CDN links, no web fonts, no external APIs. Use only what the browser and the sandbox image provide.
- No build step: write plain HTML, CSS and modern JavaScript (ES2022) that runs as-is. No frameworks, bundlers or TypeScript compilation unless the requirements demand it and the tools are preinstalled.
- Chromium blocks ES modules over `file://`. Serve the app over HTTP for tests (see Testing), or use a classic `<script defer>`.

## Layout (under src/)

- `src/index.html`: one page, semantic markup, `<meta name="viewport" content="width=device-width, initial-scale=1">`.
- `src/styles.css`: all styles. Use CSS custom properties for colours and spacing; no inline styles.
- `src/app.js`: DOM wiring only (event listeners, rendering).
- `src/logic.js`: pure functions with no DOM access (validation, state changes, formatting), exported so Node can test them.
- Keep the app state in one plain object; render from state after every change instead of patching the DOM in many places.

## HTML and accessibility

- Use real elements: `<button>` for actions, `<a>` for navigation, `<form>` with `<label for>` for inputs, `<ul>/<li>` for lists, headings in order.
- Every control has an accessible name (label text, `aria-label`, or visible text). Do not rely on colour alone.
- Keyboard works everywhere: focus is visible, Enter submits forms, Escape closes dialogs. Prefer `<dialog>` for modals.
- Announce dynamic results with an `aria-live="polite"` region.
- Give elements tests need a stable hook: role and name first, `data-testid` only when there is no good role.

## JavaScript

- `"use strict"` semantics (modules are strict by default). `const`/`let`, no globals except one app namespace if using classic scripts.
- Never build HTML from user input with `innerHTML`; use `textContent` and `createElement`.
- Validate input in `logic.js`; show errors next to the field and keep the user's input.
- Persist with `localStorage` only if the requirements ask for it; wrap `JSON.parse` in try/catch and fall back to defaults.
- Handle errors visibly; never leave the UI in a half-updated state.

## CSS

- Mobile first; one or two breakpoints with `min-width` media queries.
- Layout with flexbox or grid; no fixed pixel widths on containers.
- Respect `prefers-reduced-motion` and `prefers-color-scheme` when adding motion or themes.
- Text contrast at least 4.5:1.

## Testing (developer and tester)

- Unit-test `logic.js` with Node's built-in runner (no install needed). Name files `tests/*.test.mjs` and import from `../src/logic.js`. Run them with `harness/run_command` as `["node", "--test", "tests/**/*.test.mjs"]` (Node 22 reads each argument as a file pattern; `node --test tests/` fails with "Cannot find module").
- Browser tests with Playwright, headless Chromium. Start a local server in the same command, for example:
  `python -m http.server 8000 -d src >/dev/null 2>&1 & sleep 1; npx playwright test tests/ --project=chromium`
  or with pytest-playwright: `... & sleep 1; python -m pytest -q tests/ --browser chromium`.
- Locate elements by role and name (`getByRole('button', { name: 'Add' })`), then label, then `data-testid`. Avoid CSS selectors tied to styling.
- One test per acceptance criterion, including keyboard use and an error case. Check visible text and state, not implementation details.

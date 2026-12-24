---
name: backend-basics
description: Conventions for small Node.js backends (HTTP/JSON APIs) built and tested in the offline Podman sandbox, using only Node's built-in modules.
---

## When this skill applies

Use it only when the goal needs a server: an HTTP or REST API, data that must be shared between users, browsers or devices, server-side validation or secrets, or the goal explicitly asks for a backend, server or API.

Do not use it for simple browser apps (calculator, to-do list, timer, quiz, game, converter, form, single page). Those stay in the browser: plain HTML, CSS and JavaScript per `skills/frontend-basics/SKILL.md`, saving data in `localStorage` if needed. "Save my data" or "remember between visits" alone does not need a server. If in doubt, build no backend.

## Constraints of this sandbox

- No network at build or test time: no `npm install`, no Express, Fastify or other npm packages, no external databases or APIs. Use only Node.js 22 built-ins: `node:http`, `node:fs/promises`, `node:path`, `node:url`, `node:crypto`, `node:test`, `node:assert/strict`, and the global `fetch`.
- No build step and no TypeScript: plain ES modules (`.mjs`, or `"type": "module"` in a `package.json` with no dependencies).
- Listen on `127.0.0.1` and a port taken from `process.env.PORT` (default `3000`); tests pass port `0` to get a free port.

## Layout (under src/)

- `src/server.mjs`: creates and exports the server (`createServer(options)` returning an `http.Server`); starts listening only when run directly (`node src/server.mjs`), so tests can import it.
- `src/routes.mjs`: maps method and path to handlers; returns 404 for unknown paths and 405 for a known path with the wrong method.
- `src/logic.mjs`: pure functions with no I/O (validation, state changes), unit-tested directly.
- `src/store.mjs`: persistence. Default to a JSON file whose path comes from options or `process.env.DATA_FILE` (tests use a temp file). Read it at start; write atomically (temp file, then `rename`). In-memory only if the requirements allow data to be lost on restart.
- Full-stack goals only: put the browser files in `src/public/` (following frontend-basics) and serve them from the same server, so the page and API share one origin and need no CORS.

## HTTP and JSON

- JSON in and out: `Content-Type: application/json; charset=utf-8`. Parse request bodies with a size limit (for example 1 MB); invalid JSON returns 400.
- Status codes: 200 read/update, 201 create (with the new resource), 204 delete, 400 invalid input, 404 not found, 405 wrong method, 409 conflict, 500 unexpected error.
- Errors as `{ "error": "<message>" }`. Never send stack traces to the client; log them to stderr.
- Validate every input field in `logic.mjs` (type, required, length, range) before touching the store.
- Resource routes like `GET/POST /api/items`, `GET/PUT/DELETE /api/items/:id`; ids from `crypto.randomUUID()`.
- Static files (full-stack only): resolve the path inside `src/public/` and refuse anything that escapes it (`..`); set the content type from the extension.
- Handle `SIGTERM`/`SIGINT` by closing the server.

## Testing (developer and tester)

- Node's built-in runner, no install. Name files `tests/*.test.mjs` (tester: `tests/acceptance/*.test.mjs`). Run them with `harness/run_command` as `["node", "--test", "tests/**/*.test.mjs"]` (Node 22 reads each argument as a file pattern; `node --test tests/` fails with "Cannot find module").
- Unit-test `logic.mjs` directly. Test the API by starting the server in the test on port `0` with a temp data file, calling it with `fetch`, and closing it in `after()`:
  ```js
  import { test, before, after } from 'node:test';
  import assert from 'node:assert/strict';
  import { createServer } from '../src/server.mjs';
  let server, base;
  before(async () => {
    server = createServer({ dataFile: `/tmp/test-${process.pid}.json` });
    await new Promise(r => server.listen(0, '127.0.0.1', r));
    base = `http://127.0.0.1:${server.address().port}`;
  });
  after(() => new Promise(r => server.close(r)));
  ```
- One test per acceptance criterion, including an invalid-input case (400) and a not-found case (404). Check status codes and JSON bodies.
- Full-stack browser checks: start the server and Playwright in one command, for example
  `["sh", "-c", "PORT=8000 node src/server.mjs >/dev/null 2>&1 & sleep 1; npx playwright test tests/acceptance/ --project=chromium"]`.

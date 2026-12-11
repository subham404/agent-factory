# Offline browser calculator architecture

## Scope
Implement docs/requirements.md (goal version 3) as a single, dependency-free page. Immediate left-to-right arithmetic, not expression parsing. No TypeScript, compilation, server-side logic, network requests, persistence, or external assets.

## Files and components
- `src/index.html`: semantic main heading, labelled display, and real buttons for digits, decimal point, +, −, ×, ÷, =, and Clear. Include viewport metadata. Load `logic.js` then `app.js` as classic deferred scripts.
- `src/styles.css`: mobile-first grid, CSS variables, visible focus, accessible contrast, and fluid sizing. No inline styles.
- `src/logic.js`: pure initial-state factory, action reducer, arithmetic helper, and result formatter. No DOM access. Expose one `CalculatorLogic` browser namespace and guarded `module.exports` for Node; no other globals.
- `src/app.js`: obtain controls, translate clicks to actions, hold one state object, dispatch through the reducer, and render with `textContent`.
- `tests/logic.test.mjs`: Node built-in tests; use `createRequire` to load the CommonJS export without adding a package manifest or build step.
- Browser tests under `tests/`: use the available offline Chromium test tooling and a local static HTTP server. Direct `file://` opening also works because scripts are classic, not modules.

## Data format and flow
State is a plain object:
`{ display: string, accumulator: number|null, operator: '+'|'-'|'*'|'/'|null, phase: 'entry'|'waiting'|'result'|'error' }`.
Initial state: `{ display: '0', accumulator: null, operator: null, phase: 'entry' }`.
Actions: `{type:'digit', value:'0'..'9'}`, `{type:'decimal'}`, `{type:'operator', value:'+'|'-'|'*'|'/'}`, `{type:'equals'}`, `{type:'clear'}`.

Button activation → normalized action → pure reducer returning state → render display. Validate action values in logic; unknown actions are no-ops. Keep operand entry as text to preserve `0.` and trailing decimal zeroes; convert to Number only for arithmetic. `phase === 'entry'` with a pending operator means a second operand has begun, even when it is zero. Never infer operand presence from truthiness.

## State transitions
- Clear always returns a fresh initial state.
- Digit/decimal in waiting starts a new second-operand string and retains accumulator/operator. In result it resets the whole calculation before entering a new operand. In entry, suppress leading zeroes; decimal adds a point only if none exists, with `0.` for fresh entry.
- Operator without a pending operation stores Number(display), sets operator, and enters waiting; display remains unchanged. An operator in waiting replaces the pending operator without calculation.
- Operator during second-operand entry evaluates the pending operation, displays the result, stores it as accumulator, records the newly selected operator, and enters waiting.
- Equals computes only in entry with non-null accumulator and operator. Successful evaluation clears both and enters result. Otherwise equals is a no-op, including repeated equals.
- Operator after result stores that displayed result and starts waiting, allowing chaining.
- Division by either positive or negative zero enters error with `Error: division by zero`, clears pending operation, and never displays Infinity/NaN. Other non-finite results enter `Error: result out of range`.
- In error, all actions except Clear are no-ops. Clear is the specified recovery path and removes all error state.

## Arithmetic and presentation decisions
Use JavaScript Number operations, no eval or dynamic code. Format finite results using String(number), normalizing negative zero to `0`. This intentionally retains normal floating-point behavior; exact decimal math is out of scope. Scientific notation for very large or small finite results is acceptable. Negative results retain the minus sign. No repeated-equals memory and no precedence: `2 + 3 × 4 =` produces `20`.

## Accessibility and responsive behavior
Use button text/accessible names consistently: digits named by their digit; Decimal point, Add, Subtract, Multiply, Divide, Equals, Clear for actions, while retaining the required visible symbols. Native buttons provide Tab navigation and Enter/Space activation; do not intercept those keys or require custom shortcuts. A labelled display with a polite, atomic live region announces results and errors. Use textContent, never user-derived HTML.
Four equal grid columns with `minmax(0, 1fr)`, a fluid container with a max-width, border-box sizing, and modest padding fit 320 CSS pixels. Let long display/error strings wrap (`overflow-wrap: anywhere`, `min-width: 0`) rather than widen the page or conceal values. Use sufficiently large targets and a clearly visible keyboard focus indicator.

## Verification
Unit tests cover initial state, leading zeroes, decimal-first and duplicate decimal entry, fresh entry after result, zero second operand, operator replacement, chained operations, all four arithmetic operations, negative results, equals no-ops, divide-by-zero and Clear from every phase. Include non-finite-result handling and negative-zero formatting.
Browser tests verify visible controls and display, `8 ÷ 2 = → 4`, `2 + 3 × 4 = → 20`, division error and Clear, pointer interaction, Tab plus Enter/Space activation, accessible display/names, and no horizontal page scrolling at 320px (also with long values/errors). Test offline with no external resource dependencies.

## Trade-offs and assumptions
A small explicit state machine is easier to test than an expression parser. Guarded dual browser/CommonJS exports keep direct offline opening and Node tests working without extra configuration. Native keyboard button activation satisfies keyboard access; calculator-style digit shortcuts are not required. Error state is deliberately Clear-only because other recovery semantics are unspecified. Floating-point artifacts and scientific notation are accepted under the requirements' numeric precision scope.

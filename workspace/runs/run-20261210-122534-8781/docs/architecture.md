# Offline calculator architecture

## Scope and layout

A single static page calculates locally, without a build, account, persistence, network request or external dependency. It must work when `src/index.html` is opened directly as well as over local HTTP.

- `src/index.html`: viewport metadata, calculator landmark/heading, readable display and pending-operator indicator, and native buttons for digits, decimal, four operators, equals and clear.
- `src/styles.css`: mobile-first responsive grid, colours, spacing and focus styles; allow the display itself to scroll horizontally without widening the page.
- `src/logic.js`: pure initial-state and transition functions plus arithmetic/formatting helpers; no DOM. Use a classic script exposing one calculator-logic namespace in the browser and CommonJS exports in Node, so it works over `file://` and in Node's built-in tests without a build or module server.
- `src/app.js`: deferred classic script loaded after logic; translates button and keyboard events into actions, holds one state object and renders it using `textContent` and button attributes. No dynamic HTML from input.
- `tests/*.test.mjs`: Node unit tests for transitions and arithmetic; browser tests use the available headless Chromium tooling against the static page (local HTTP is acceptable for tests).

## State and flow

The plain state contains `display` (string, initially `"0"`), `phase` (`entry`, `waiting`, `result`, or `error`), and either a pending `{left, operator}` or null. `left` is a finite numeric value already rounded if computed; `display` preserves an in-progress entry, including `0.` and trailing zeroes. A separate second-operand flag is unnecessary: with a pending operator, `waiting` means none entered and `entry` means the second operand exists. Error state stores its visible message in `display` and has no pending operation. Input actions are digit, decimal, operator, equals and clear; a pure transition returns the next complete state, then the UI renders it.

- Initial state is `entry` with `0`. In `entry`, digits replace a lone leading `0` or append; count digits excluding the decimal and ignore additions beyond 12. Count after considering leading-zero replacement. Decimal appends once, or is ignored if already present. In `waiting`, the first digit or decimal starts the second operand (`0.` for decimal). In `result`, it starts a fresh first operand the same way.
- With no pending operation, operator saves the numeric display as `left`, records the operator and enters `waiting`. In `waiting`, an operator replaces the pending operator without changing `left`. With a pending operation and an entered second operand, operator first evaluates and rounds; on success it displays the result, saves it as the new `left`, and enters `waiting` with the newly selected operator. This deliberately evaluates left-to-right, not by precedence.
- Equals evaluates only when a pending operator and second operand exist; success clears pending and enters `result`. Otherwise it does nothing, including on repeated equals. Operator after a result uses that result as `left`. Clear always restores the initial state.
- Division checks numeric zero (including `0.0`) before arithmetic. A non-finite arithmetic result is an error. On success, round with `Number(value.toPrecision(10))`, normalize negative zero to `0`, and display with `String(rounded)`; this drops unnecessary trailing zeroes and allows readable scientific notation. Use that same rounded number in subsequent calculations, not the unrounded intermediate. Finite underflow to zero follows JavaScript number semantics; this is not financial-grade arithmetic.
- Division by zero displays exactly `Cannot divide by zero`; non-finite results display exactly `Result out of range`. In error, clear resets; digit or decimal resets and applies that input; operators and equals do nothing. Never render `Infinity` or `NaN`. Evaluation failure during chaining must not install the new operator.

## Interaction and accessibility

All buttons have visible symbols/text and clear accessible names (for example Add, Subtract, Multiply, Divide, Equals, Clear); show the pending operator visibly and expose its state accessibly, e.g. `aria-pressed` on operator buttons. Use a polite live region for display and error updates, with the entire value available to assistive technology even if visually scrollable. Keep focus on the activating control and use a high-contrast visible focus indicator. Keep DOM and tab order logical, use real buttons with sufficiently large touch targets, text contrast of at least 4.5:1, and a fluid grid that fits 320 CSS pixels without page-level horizontal overflow.

Map digit keys, `.`, `+`, `-`, `*`, `/`, `=`, and Escape to the same actions as buttons. Enter dispatches equals only when focus is not on a button; on a focused button leave Enter and Space to native activation, avoiding double dispatch. Prevent default browser behavior only for handled shortcuts; leave Tab/Shift+Tab and unrelated keys alone. Avoid intercepting shortcuts with modifier keys. Display and indicator are rendered from state after every action.

## Test strategy

- Unit tests cover initial state, all four operations, decimals and duplicate decimal, leading zeros and 12-digit limit (including decimal digits and replacement of leading zero); verify typed entry preserves trailing decimal/zeroes.
- Cover operator replacement, sequential chaining, incomplete and repeated equals, result-to-operator and result-to-new-entry, negative result reuse, and clear at each phase.
- Check division by integer and decimal zero, non-finite overflow, error recovery and ignored actions, 10-significant-digit rounding (`0.1 + 0.2`), rounding before chaining, scientific notation reuse and negative-zero normalization.
- Browser tests exercise pointer and keyboard equivalents, Escape, focused-button Enter/Space without duplicate actions, Tab order/focus, accessible names/live updates and visible pending operator. At 320px verify no horizontal page overflow and access to a long display/error; verify direct file opening and offline operation with no external requests. Use role/name selectors and assert observable results.

## Decisions and risks

JavaScript binary floating point and 10-significant-digit rounding meet the stated scope but are not exact decimal accounting. Classic scripts avoid `file://` ES-module restrictions at the cost of one browser namespace; do not introduce dependencies or a build step. Long values can require scrolling inside the display. Sequential operation and rounding are product assumptions from the requirements; revisit if expression precedence or financial precision is expected.

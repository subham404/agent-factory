# Browser calculator requirements

## Scope and assumptions
A small, single-page calculator using immediate, left-to-right binary operations; no TypeScript file is required. The initial display is `0`. Calculations do not use operator precedence.

## User stories and acceptance criteria

### Enter numbers
As a user, I want to enter numbers so that I can calculate with them.
- Visible digit buttons `0`–`9` and a decimal-point button enter a number shown on the display. Leading zeroes are not accumulated; a decimal point entered first produces `0.`.
- Only one decimal point is accepted per operand; additional decimal-point presses do not change it.
- After an operator, the next digit or decimal point starts the second operand. After a result, entering a digit or decimal point starts a new calculation.

### Perform arithmetic
As a user, I want basic arithmetic so that I can calculate a result.
- Visible `+`, `−`, `×`, `÷`, and `=` buttons support addition, subtraction, multiplication, and division. For example, `8 ÷ 2 =` displays `4`.
- Choosing an operator after the first operand stores it; choosing a different operator before entering the second operand replaces the pending operator.
- Choosing an operator after a second operand evaluates the pending operation and uses the result as the first operand of the next operation: `2 + 3 × 4 =` displays `20`.
- `=` evaluates only when both operands and an operator are present; otherwise it leaves the display unchanged. Pressing `=` again after a result also leaves it unchanged. An operator after a result starts a new operation with that result.
- Negative results are displayed with a minus sign. Division by zero displays a clear error rather than a numeric result; `Clear` returns the calculator to its initial state.

### Clear and use the interface
As a user, I want to reset and operate the calculator easily so that I can correct mistakes and use it in a browser.
- A visible `Clear` button resets the display to `0` and removes any pending operand, operator, result, or error.
- All calculator controls can be activated by pointer and reached and activated by keyboard. Controls have accessible names and the display is available to assistive technology.
- The calculator and its display remain usable without horizontal scrolling on a 320 CSS-pixel-wide viewport.

## Out of scope
Scientific functions, parentheses, expression history, memory, currency conversion, accounts, persistence, and direct entry of a negative operand are not required. Precise decimal-arithmetic guarantees beyond normal browser numeric behavior are not specified.

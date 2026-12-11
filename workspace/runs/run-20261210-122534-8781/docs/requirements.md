# Browser calculator requirements

## Goal and scope
A small, client-side calculator for basic arithmetic using on-screen controls or a keyboard. It evaluates one operation at a time; it is not an expression editor. The display starts at `0`. No account or network service is required for calculation.

## User stories and acceptance criteria

### 1. Enter numbers and calculate
As a user, I want to enter numbers and perform arithmetic so that I can get an answer quickly.

- The calculator provides digits 0–9, decimal point, addition (+), subtraction (−), multiplication (×), division (÷), equals (=), and clear (C) controls, plus a readable display.
- Clicking `1`, `2`, `+`, `3`, `=` displays `15`. `9 − 4 =` displays `5`; `6 × 7 =` displays `42`; `8 ÷ 2 =` displays `4`.
- A decimal point starts a fractional part; starting with decimal displays `0.`. A second decimal point in the same entry is ignored. `1.5 + 2.25 =` displays `3.75`.
- Leading zeros are suppressed for integer entry, except the zero before a decimal point. Entering `0`, `0`, `5` displays `5`.
- Each typed operand is limited to 12 digits, excluding the decimal point; additional digits are ignored. Results may contain a minus sign or scientific notation.

### 2. Continue or restart a calculation
As a user, I want predictable behavior when I change an operation or continue from an answer.

- Selecting an operator after an entered number stores that number and operator; the next digit or decimal point starts the second operand. The stored operator is visibly indicated until it is resolved or cleared.
- Selecting another operator before entering the second operand replaces the pending operator. For example, `8 + × 2 =` displays `16`.
- Selecting an operator after a complete second operand evaluates the pending operation first, displays its result, and makes the newly selected operator pending. `2 + 3 × 4 =` displays `20`, not `14`.
- Equals with a pending operator and second operand evaluates the operation; equals with no complete pending operation leaves the display unchanged. Repeated equals does not repeat the last operation.
- After a result, selecting an operator uses the result as the first operand; entering a digit or decimal point starts a new calculation. Negative results can be used in further operations (for example, `2 − 5 = + 1 =` displays `-2`).
- Clear at any time resets the display to `0`, removes the pending operator and error, and starts a fresh calculation.

### 3. Understand and recover from errors
As a user, I want invalid calculations to be clearly explained and easily recoverable.

- Dividing by zero, including decimal zero, displays a visible `Cannot divide by zero` error instead of an answer; no `Infinity` or `NaN` is shown as a result.
- If a calculation produces a non-finite numeric result, display a visible `Result out of range` error instead of an answer.
- While an error is displayed, clear resets the calculator; entering a digit or decimal point starts a new calculation with that input. Other controls leave the error unchanged.
- Computed finite results are rounded to 10 significant digits before display and before use in the next operation, to suppress common floating-point artifacts: `0.1 + 0.2 =` displays `0.3`. Scientific notation may be used for very large or small results, but the result must remain readable and usable in a subsequent operation.

### 4. Use the calculator comfortably
As a user, I want controls that work across common devices and input methods.

- All controls are visibly labeled and operable with a mouse or touch. At a 320 CSS pixel viewport width, all controls and the complete displayed value or error are available without horizontal page scrolling; long values may scroll within the display.
- Keyboard digits and `.` enter numbers; `+`, `-`, `*`, and `/` select operations; `=` evaluates; Escape clears. Enter evaluates when focus is not on a button; when a button is focused, Enter and Space activate that button normally.
- Tab and Shift+Tab move focus through controls in a logical order, and the focused control has a visible focus indicator. Controls have accessible names matching their function, and display updates, including errors, are exposed to assistive technology.
- The calculator can be opened and used in a current desktop or mobile browser without installing an app or signing in.

## Out of scope
- Parentheses, operator precedence, expression editing, history, memory, percentages, scientific functions, and direct entry of signed operands (negative results remain usable).
- Repeated-equals replay, localization of decimal separators, persistence between visits, accounts, and server-side calculations.
- Financial-grade arbitrary precision and exact decimal accounting.

## Assumptions
- Sequential evaluation and 10-significant-digit result rounding are intentional product choices for this small calculator; confirm before implementation if expression-style behavior or financial precision is required.

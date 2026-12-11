import { createRequire } from 'node:module';
import test from 'node:test';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { initialState, transition, calculate } = require('../src/logic.js');

function run(...actions) {
  return actions.reduce((state, action) => transition(state, action), initialState());
}
const digit = (value) => ({ type: 'digit', value: String(value) });
const op = (value) => ({ type: 'operator', value });
const decimal = { type: 'decimal' };
const equals = { type: 'equals' };
const clear = { type: 'clear' };

test('initial display and state are zero in entry phase', () => {
  assert.deepEqual(initialState(), { display: '0', phase: 'entry', pending: null });
});

test('all four basic operations produce their expected results', () => {
  for (const [actions, expected] of [
    [[digit(1), digit(2), op('+'), digit(3), equals], '15'],
    [[digit(9), op('-'), digit(4), equals], '5'],
    [[digit(6), op('*'), digit(7), equals], '42'],
    [[digit(8), op('/'), digit(2), equals], '4'],
  ]) assert.equal(run(...actions).display, expected);
});

test('decimal starts as 0., ignores duplicate points, and preserves trailing entry zeroes', () => {
  assert.equal(transition(initialState(), decimal).display, '0.');
  assert.equal(run(decimal, digit(5), decimal, digit(0)).display, '0.50');
  assert.equal(run(digit(1), decimal, digit(5), op('+'), digit(2), decimal, digit(2), digit(5), equals).display, '3.75');
});

test('integer leading zeroes are suppressed while decimal zero remains', () => {
  assert.equal(run(digit(0), digit(0), digit(5)).display, '5');
  assert.equal(run(digit(0), decimal, digit(0), digit(5)).display, '0.05');
});

test('each operand accepts at most 12 digits excluding the decimal', () => {
  assert.equal(run(...'1234567890123'.split('').map(digit)).display, '123456789012');
  assert.equal(run(...'123456789012'.split('').map(digit), decimal, digit(3)).display, '123456789012.');
  assert.equal(run(digit(0), ...'123456789012'.split('').map(digit)).display, '123456789012');
});

test('operator is pending, is replaced before second operand, and answer can be reused', () => {
  const replaced = run(digit(8), op('+'), op('*'), digit(2), equals);
  assert.equal(replaced.display, '16');
  assert.equal(replaced.pending, null);
  assert.equal(run(digit(2), op('-'), digit(5), equals, op('+'), digit(1), equals).display, '-2');
});

test('operators chain left-to-right after a complete second operand', () => {
  const result = run(digit(2), op('+'), digit(3), op('*'), digit(4), equals);
  assert.equal(result.display, '20');
  assert.equal(result.phase, 'result');
});

test('equals without an operand and repeated equals do not replay calculations', () => {
  assert.equal(run(digit(8), op('+'), equals).display, '8');
  assert.equal(run(digit(2), op('+'), digit(3), equals, equals).display, '5');
});

test('answer followed by a digit or decimal starts a fresh operand', () => {
  assert.equal(run(digit(2), op('+'), digit(3), equals, digit(7)).display, '7');
  const fractional = run(digit(2), op('+'), digit(3), equals, decimal, digit(5));
  assert.equal(fractional.display, '0.5');
  assert.equal(fractional.pending, null);
});

test('negative result can be used again and negative zero is normalized', () => {
  assert.equal(run(digit(2), op('-'), digit(5), equals, op('+'), digit(1), equals).display, '-2');
  assert.equal(calculate(0, '-', 0).value, 0);
});

test('clear resets entry, waiting, result, and error states', () => {
  for (const state of [
    run(digit(7)), run(digit(7), op('+')), run(digit(7), op('+'), digit(2), equals),
    run(digit(1), op('/'), digit(0), equals),
  ]) assert.deepEqual(transition(state, clear), initialState());
});

test('integer and decimal division by zero show the specified recoverable error', () => {
  for (const actions of [
    [digit(8), op('/'), digit(0), equals],
    [digit(8), op('/'), decimal, digit(0), equals],
  ]) {
    const state = run(...actions);
    assert.equal(state.display, 'Cannot divide by zero');
    assert.equal(state.phase, 'error');
    assert.equal(state.pending, null);
  }
});

test('non-finite arithmetic produces a visible range error instead of Infinity or NaN', () => {
  const state = transition({ display: '2', phase: 'entry', pending: { left: Number.MAX_VALUE, operator: '*' } }, equals);
  assert.equal(state.display, 'Result out of range');
  assert.equal(state.phase, 'error');
  assert.equal(state.pending, null);
  assert.doesNotMatch(state.display, /Infinity|NaN/);
});

test('error ignores operators and equals; digit and decimal start a new calculation', () => {
  const error = run(digit(1), op('/'), digit(0), equals);
  assert.deepEqual(transition(transition(error, op('+')), equals), error);
  assert.equal(transition(error, digit(4)).display, '4');
  assert.equal(transition(error, decimal).display, '0.');
});

test('finite values round to 10 significant digits before display and chaining', () => {
  assert.equal(run(decimal, digit(1), op('+'), decimal, digit(2), equals).display, '0.3');
  const chained = run(decimal, digit(1), op('+'), decimal, digit(2), op('+'), digit(1), digit(0), digit(0), equals);
  assert.equal(chained.display, '100.3');
});

test('scientific-notation results remain usable in subsequent operations', () => {
  const result = run(...'999999999999'.split('').map(digit), op('*'), ...'999999999999'.split('').map(digit), op('-'));
  assert.equal(result.phase, 'waiting');
  assert.match(result.display, /e\+/i);
  const entered = transition(result, digit(1));
  assert.equal(entered.phase, 'entry');
  assert.equal(entered.pending.left, Number(result.display));
});

test('invalid actions leave the state unchanged', () => {
  const state = run(digit(1));
  assert.equal(transition(state, { type: 'digit', value: 'x' }), state);
  assert.equal(transition(state, { type: 'operator', value: '^' }), state);
  assert.equal(transition(state, null), state);
});

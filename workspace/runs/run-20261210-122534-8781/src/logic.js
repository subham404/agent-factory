(function (root, factory) {
  'use strict';
  const logic = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = logic;
    module.exports.initialState = logic.initialState;
    module.exports.transition = logic.transition;
    module.exports.calculate = logic.calculate;
  } else root.CalculatorLogic = logic;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function initialState() {
    return { display: '0', phase: 'entry', pending: null };
  }

  function calculate(left, operator, right) {
    if (operator === '/' && right === 0) return { error: 'Cannot divide by zero' };
    let value;
    switch (operator) {
      case '+': value = left + right; break;
      case '-': value = left - right; break;
      case '*': value = left * right; break;
      case '/': value = left / right; break;
      default: return { error: 'Result out of range' };
    }
    if (!Number.isFinite(value)) return { error: 'Result out of range' };
    const rounded = Number(value.toPrecision(10));
    if (!Number.isFinite(rounded)) return { error: 'Result out of range' };
    return { value: Object.is(rounded, -0) ? 0 : rounded };
  }

  function transition(state, action) {
    if (!action || typeof action.type !== 'string') return state;
    if (action.type === 'clear') return initialState();
    const digit = action.type === 'digit' && typeof action.value === 'string' && /^[0-9]$/.test(action.value);
    const decimal = action.type === 'decimal';
    if (state.phase === 'error') {
      if (!digit && !decimal) return state;
      state = initialState();
    }
    if (digit || decimal) {
      const fresh = state.phase === 'waiting' || state.phase === 'result';
      let display = fresh ? '0' : state.display;
      if (digit) {
        const candidate = display === '0' ? action.value : display + action.value;
        if (candidate.replace('.', '').length > 12) return state;
        display = candidate;
      } else if (!display.includes('.')) {
        display += '.';
      }
      return { display, phase: 'entry', pending: state.phase === 'result' ? null : state.pending };
    }
    if (action.type === 'operator' && ['+', '-', '*', '/'].includes(action.value)) {
      if (!state.pending) {
        return { display: state.display, phase: 'waiting', pending: { left: Number(state.display), operator: action.value } };
      }
      if (state.phase === 'waiting') {
        return { display: state.display, phase: 'waiting', pending: { left: state.pending.left, operator: action.value } };
      }
      const result = calculate(state.pending.left, state.pending.operator, Number(state.display));
      if (result.error) return { display: result.error, phase: 'error', pending: null };
      return { display: String(result.value), phase: 'waiting', pending: { left: result.value, operator: action.value } };
    }
    if (action.type === 'equals' && state.pending && state.phase === 'entry') {
      const result = calculate(state.pending.left, state.pending.operator, Number(state.display));
      if (result.error) return { display: result.error, phase: 'error', pending: null };
      return { display: String(result.value), phase: 'result', pending: null };
    }
    return state;
  }

  return { initialState, transition, calculate };
});

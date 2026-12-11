(function () {
  'use strict';
  const logic = window.CalculatorLogic;
  const display = document.getElementById('display');
  const pending = document.getElementById('pending');
  const keys = document.querySelector('.keys');
  const operators = keys.querySelectorAll('[data-action="operator"]');
  const names = { '+': 'Add', '-': 'Subtract', '*': 'Multiply', '/': 'Divide' };
  const symbols = { '+': '+', '-': '\u2212', '*': '\u00d7', '/': '\u00f7' };
  let state = logic.initialState();

  function render() {
    display.textContent = state.display;
    const operator = state.pending && state.pending.operator;
    pending.textContent = operator ? 'Pending: ' + symbols[operator] + ' (' + names[operator] + ')' : 'No operation pending';
    operators.forEach(function (button) {
      button.setAttribute('aria-pressed', String(button.dataset.value === operator));
    });
    display.scrollLeft = display.scrollWidth;
  }

  function dispatch(action) {
    state = logic.transition(state, action);
    render();
  }

  keys.addEventListener('click', function (event) {
    const button = event.target.closest('button[data-action]');
    if (!button || !keys.contains(button)) return;
    dispatch({ type: button.dataset.action, value: button.dataset.value });
  });

  document.addEventListener('keydown', function (event) {
    if (event.ctrlKey || event.altKey || event.metaKey || (event.shiftKey && event.key !== '+' && event.key !== '*')) return;
    let action;
    if (/^[0-9]$/.test(event.key)) action = { type: 'digit', value: event.key };
    else if (event.key === '.') action = { type: 'decimal' };
    else if (['+', '-', '*', '/'].includes(event.key)) action = { type: 'operator', value: event.key };
    else if (event.key === '=') action = { type: 'equals' };
    else if (event.key === 'Escape') action = { type: 'clear' };
    else if (event.key === 'Enter' && !(document.activeElement instanceof HTMLButtonElement)) action = { type: 'equals' };
    if (action) {
      event.preventDefault();
      dispatch(action);
    }
  });
  render();
})();

import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const require = createRequire(import.meta.url);
const { test, expect } = require('@playwright/test');
const calculatorUrl = pathToFileURL(resolve('src/index.html')).href;
const display = (page) => page.getByRole('status');

test.beforeEach(async ({ page }) => {
  await page.goto(calculatorUrl);
});

test('loads the static page offline with named native controls and live display', async ({ page }) => {
  const externalRequests = [];
  page.on('request', request => {
    if (/^https?:/i.test(request.url())) externalRequests.push(request.url());
  });
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Calculator' })).toBeVisible();
  for (const name of ['Add', 'Subtract', 'Multiply', 'Divide', 'Equals', 'Clear']) {
    await expect(page.getByRole('button', { name })).toBeVisible();
  }
  await expect(display(page)).toHaveText('0');
  await expect(display(page)).toHaveAttribute('aria-live', 'polite');
  await expect(display(page)).toHaveAttribute('aria-atomic', 'true');
  await expect(page.locator('#pending')).toHaveAttribute('aria-live', 'polite');
  expect(externalRequests).toEqual([]);
});

test('mouse input calculates, visibly indicates pending operation and recovers from divide-by-zero', async ({ page }) => {
  await page.getByRole('button', { name: '1', exact: true }).click();
  await page.getByRole('button', { name: '2', exact: true }).click();
  await page.getByRole('button', { name: 'Add' }).click();
  await expect(page.getByRole('button', { name: 'Add' })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#pending')).toContainText('Pending');
  await page.getByRole('button', { name: '3', exact: true }).click();
  await page.getByRole('button', { name: 'Equals' }).click();
  await expect(display(page)).toHaveText('15');
  await expect(page.getByRole('button', { name: 'Add' })).toHaveAttribute('aria-pressed', 'false');

  await page.getByRole('button', { name: 'Clear' }).click();
  await page.getByRole('button', { name: '8', exact: true }).click();
  await page.getByRole('button', { name: 'Divide' }).click();
  await page.getByRole('button', { name: '0', exact: true }).click();
  await page.getByRole('button', { name: 'Equals' }).click();
  await expect(display(page)).toHaveText('Cannot divide by zero');
  await page.getByRole('button', { name: '4', exact: true }).click();
  await expect(display(page)).toHaveText('4');
});

test('keyboard shortcuts compute and Escape clears; focused buttons keep native Enter and Space activation', async ({ page }) => {
  await page.locator('body').click({ position: { x: 2, y: 2 } });
  await page.keyboard.press('1');
  await page.keyboard.press('2');
  await page.keyboard.press('+');
  await page.keyboard.press('3');
  await page.keyboard.press('=');
  await expect(display(page)).toHaveText('15');
  await page.keyboard.press('Escape');
  await expect(display(page)).toHaveText('0');

  const one = page.getByRole('button', { name: '1', exact: true });
  await one.focus();
  await page.keyboard.press('Enter');
  await expect(display(page)).toHaveText('1');
  const add = page.getByRole('button', { name: 'Add' });
  await add.focus();
  await page.keyboard.press('Enter');
  await expect(add).toHaveAttribute('aria-pressed', 'true');
  const two = page.getByRole('button', { name: '2', exact: true });
  await two.focus();
  await page.keyboard.press('Space');
  await expect(display(page)).toHaveText('2');
  await page.getByRole('button', { name: 'Equals' }).click();
  await expect(display(page)).toHaveText('3');
});

test('Tab order follows controls and focused buttons have a visible focus indicator', async ({ page }) => {
  await page.locator('body').focus();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('button', { name: 'Clear' })).toBeFocused();
  const focusStyle = await page.getByRole('button', { name: 'Clear' }).evaluate(element => {
    const style = getComputedStyle(element);
    return { outlineStyle: style.outlineStyle, outlineWidth: style.outlineWidth };
  });
  expect(focusStyle.outlineStyle).not.toBe('none');
  expect(parseFloat(focusStyle.outlineWidth)).toBeGreaterThan(0);
  await page.keyboard.press('Tab');
  await expect(page.getByRole('button', { name: 'Divide' })).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(page.getByRole('button', { name: 'Clear' })).toBeFocused();
});

test('320px viewport has no page-level horizontal overflow and exposes a long entry and error', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await expect(page.getByRole('button', { name: 'Decimal point' })).toBeVisible();
  const digits = page.getByRole('button', { name: '9', exact: true });
  for (let i = 0; i < 12; i++) await digits.click();
  await expect(display(page)).toHaveText('999999999999');
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    page: document.documentElement.scrollWidth,
    displayClient: document.querySelector('#display').clientWidth,
    displayScroll: document.querySelector('#display').scrollWidth,
    displayOverflow: getComputedStyle(document.querySelector('#display')).overflowX,
  }));
  expect(dimensions.page).toBeLessThanOrEqual(dimensions.viewport);
  expect(dimensions.displayOverflow).toBe('auto');
  expect(dimensions.displayClient).toBeGreaterThan(0);
  expect(dimensions.displayScroll).toBeGreaterThanOrEqual(dimensions.displayClient);
  await page.getByRole('button', { name: 'Clear' }).click();
  await page.getByRole('button', { name: '8', exact: true }).click();
  await page.getByRole('button', { name: 'Divide' }).click();
  await page.getByRole('button', { name: '0', exact: true }).click();
  await page.getByRole('button', { name: 'Equals' }).click();
  await expect(display(page)).toHaveText('Cannot divide by zero');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
});

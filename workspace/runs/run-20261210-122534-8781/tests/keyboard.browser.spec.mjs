import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const require = createRequire(import.meta.url);
const { test, expect } = require('@playwright/test');
const url = pathToFileURL(resolve('src/index.html')).href;
const display = page => page.getByRole('status');

// Press the actual physical keys, not Playwright's unmodified '+' or '*' key.
async function shiftedKey(page, physicalKey) {
  await page.keyboard.down('Shift');
  await page.keyboard.press(physicalKey);
  await page.keyboard.up('Shift');
}

test.beforeEach(async ({ page }) => {
  await page.goto(url);
});

test('Enter evaluates a pending calculation when focus is not on a button', async ({ page }) => {
  await expect(page.locator('body')).toBeFocused();
  await page.keyboard.press('9');
  await page.keyboard.press('-');
  await expect(page.getByRole('button', { name: 'Subtract' })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('4');
  await expect(display(page)).toHaveText('4');
  await page.keyboard.press('Enter');
  await expect(display(page)).toHaveText('5');
  await expect(page.getByRole('button', { name: 'Subtract' })).toHaveAttribute('aria-pressed', 'false');
});

test('keyboard decimal and subtraction enter fractions and ignore a duplicate decimal', async ({ page }) => {
  await page.keyboard.press('.');
  await expect(display(page)).toHaveText('0.');
  await page.keyboard.press('5');
  await page.keyboard.press('.');
  await page.keyboard.press('0');
  await expect(display(page)).toHaveText('0.50');
  await page.keyboard.press('-');
  await page.keyboard.press('.');
  await page.keyboard.press('2');
  await page.keyboard.press('5');
  await page.keyboard.press('=');
  await expect(display(page)).toHaveText('0.25');
});

test('Shift plus Equal sends a real shifted plus and selects addition', async ({ page }) => {
  await page.evaluate(() => {
    window.recordedKeys = [];
    document.addEventListener('keydown', event => window.recordedKeys.push({ key: event.key, code: event.code, shiftKey: event.shiftKey }));
  });
  await page.keyboard.press('1');
  await page.keyboard.press('2');
  await shiftedKey(page, 'Equal');
  expect(await page.evaluate(() => window.recordedKeys)).toContainEqual({ key: '+', code: 'Equal', shiftKey: true });
  await expect(page.getByRole('button', { name: 'Add' })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('3');
  await page.keyboard.press('=');
  await expect(display(page)).toHaveText('15');
});

test('Shift plus Digit8 sends a real shifted asterisk and selects multiplication', async ({ page }) => {
  await page.evaluate(() => {
    window.recordedKeys = [];
    document.addEventListener('keydown', event => window.recordedKeys.push({ key: event.key, code: event.code, shiftKey: event.shiftKey }));
  });
  await page.keyboard.press('6');
  await shiftedKey(page, 'Digit8');
  expect(await page.evaluate(() => window.recordedKeys)).toContainEqual({ key: '*', code: 'Digit8', shiftKey: true });
  await expect(page.getByRole('button', { name: 'Multiply' })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('7');
  await page.keyboard.press('=');
  await expect(display(page)).toHaveText('42');
});

test('keyboard slash selects division and equals evaluates', async ({ page }) => {
  await page.keyboard.press('8');
  await page.keyboard.press('/');
  await expect(page.getByRole('button', { name: 'Divide' })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('2');
  await page.keyboard.press('=');
  await expect(display(page)).toHaveText('4');
});

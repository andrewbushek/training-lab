const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const root = path.join(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
test('Training keeps existing activity and recovery routes together', () => {
  const nav = read('components/TrainingNavigation.tsx');
  assert.match(nav, /aria-label="Training views"/);
  assert.match(nav, /href="\/activities"/);
  assert.match(nav, /href="\/recovery"/);
  assert.match(nav, /aria-current=/);
  for (const file of ['app/activities/page.tsx', 'app/recovery/page.tsx']) {
    assert.match(read(file), /<TrainingNavigation \/>/);
  }
  const shell = read('components/Shell.tsx');
  assert.match(shell, /current === "\/activity" \|\| current === "\/recovery"/);
});
test('Meals opens daily photo review with disclosed automatic analysis', () => {
  assert.match(read('components/Shell.tsx'), /href: "\/health", label: "Meals"/);
  assert.match(read('app/health/page.tsx'), /<DailyMealPhotos/);
  assert.match(read('components/DailyMealPhotos.tsx'), /Choosing photos sends them and your description to Anthropic for an estimate right away/);
});
test('mobile section controls cannot overlay scrolled content; status notices scroll with page', () => {
  const css = read('app/globals.css');
  assert.match(css, /\.seg \{ flex: none; position: static;/);
  assert.match(css, /\.top \{ flex: none; position: relative;/);
  assert.match(css, /safe-area-inset-bottom/);
  const shell = read('components/Shell.tsx');
  // The status notice lives inside the scrolling page, never as fixed chrome above it.
  assert.ok(shell.indexOf('<main') < shell.indexOf('className="status-line"'));
  assert.ok(shell.indexOf('className="status-line"') < shell.indexOf('</main>'));
  assert.match(shell, /not live Garmin data/);
  assert.doesNotMatch(shell, /<ThemeSwitch/);
  assert.match(shell, /<ThemeSettings/);
});

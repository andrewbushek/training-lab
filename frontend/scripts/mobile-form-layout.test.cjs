// Source-level layout guards. Real-device Safari checks remain a release check.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const globals = fs.readFileSync(path.join(__dirname, '../app/globals.css'), 'utf8');
const media = fs.readFileSync(path.join(__dirname, '../app/media.css'), 'utf8');
const rules = css => [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, selector, body]) => ({
  selectors: selector.replace(/\/\*[\s\S]*?\*\//g, '').trim().split(',').map(value => value.trim()),
  body,
}));
const matching = (css, selector) => rules(css).filter(rule => rule.selectors.includes(selector));
const declaration = (rule, property, value) => {
  assert.match(rule.body, new RegExp(`${property}\\s*:\\s*${value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*(?:;|$)`));
};

test('form grid tracks can shrink on desktop and phone instead of using intrinsic input widths', () => {
  const grids = matching(globals, '.form-grid');
  assert.equal(grids.length, 2, 'Check both the default and responsive form grid');
  declaration(grids[0], 'grid-template-columns', 'repeat(2, minmax(0, 1fr))');
  declaration(grids[1], 'grid-template-columns', 'minmax(0, 1fr)');
  declaration(matching(globals, '.form-grid > *')[0], 'min-width', '0');
  declaration(matching(globals, 'label')[0], 'min-width', '0');
});

test('text, numeric, file, select and textarea controls fit their container without stretching checkboxes', () => {
  // Keep input specificity low so purpose-built widths (e.g. .search) still win.
  const selector = ':where(input:not([type="checkbox"]):not([type="radio"]))';
  const bounded = matching(globals, selector)[0];
  assert.ok(bounded, 'Native inputs must be bounded explicitly, including the file picker');
  assert.deepEqual(bounded.selectors, [selector, 'select', 'textarea']);
  declaration(bounded, 'width', '100%');
  declaration(bounded, 'min-width', '0');
  declaration(bounded, 'max-width', '100%');
  assert.doesNotMatch(globals, /input\s*\{[^{}]*width\s*:\s*100%/);
});

test('photo and voice capture fit a narrow card without hiding content', () => {
  const photo = matching(media, '.media-capture')[0];
  declaration(photo, 'min-width', '0');
  declaration(photo, 'max-width', '100%');
  const voice = matching(media, '.voice-start > span:last-child')[0];
  declaration(voice, 'min-width', '0');
  declaration(voice, 'overflow-wrap', 'anywhere');
  assert.doesNotMatch(globals + media, /overflow-x\s*:\s*(?:hidden|clip)/);
});

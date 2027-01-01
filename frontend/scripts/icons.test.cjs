'use strict';
// The header, the browser tab and every saved copy of the app must show the same logo.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const root = path.join(__dirname, '..');
const read = (file, encoding) => fs.readFileSync(path.join(root, file), encoding);
const shapes = source => [...source.matchAll(/ d="([^"]+)"/g)].map(match => match[1]);
const manifest = JSON.parse(read('public/manifest.webmanifest', 'utf8'));
const linked = [...read('app/layout.tsx', 'utf8').matchAll(/url: "([^"]+)", sizes: "([^"]+)"/g)].map(([, src, sizes]) => ({ src, sizes }));
const icons = [...manifest.icons, ...linked];

test('the header and the icon file hold the same drawing', () => {
  const logo = shapes(read('components/Logo.tsx', 'utf8'));
  assert.equal(logo.length, 2);
  assert.deepEqual(shapes(read('app/icon.svg', 'utf8')), logo);
});

test('every icon a phone, tab or computer can pick exists at the size it claims', () => {
  assert.ok(manifest.icons.some(icon => icon.purpose === 'maskable'));
  assert.ok(linked.some(icon => icon.src.startsWith('/favicon.ico')) && linked.some(icon => icon.src.startsWith('/icons/apple-touch-icon.png')));
  for (const { src, sizes } of icons) {
    const file = src.split('?')[0];
    if (file === '/icon.svg') continue; // Next serves app/icon.svg here; the first test reads it.
    const bytes = read(`public${file}`);
    if (file.endsWith('.png')) assert.equal(`${bytes.readUInt32BE(16)}x${bytes.readUInt32BE(20)}`, sizes, file);
  }
});

test('computers get a rounded tile, and phones a full square to cut into their own shape', () => {
  // The color type in a PNG header: 6 has clear areas, 2 is solid to the corners.
  const solid = file => read(`public/icons/${file}`)[25] === 2;
  for (const file of ['icon-192.png', 'icon-512.png']) assert.ok(!solid(file), file);
  for (const file of ['icon-maskable-512.png', 'apple-touch-icon.png']) assert.ok(solid(file), file);
});

test('the shortcut icon is sharp from a tab to a desktop', () => {
  const ico = read('public/favicon.ico');
  assert.deepEqual([ico.readUInt16LE(0), ico.readUInt16LE(2)], [0, 1]);
  const widths = Array.from({ length: ico.readUInt16LE(4) }, (_, index) => ico[6 + index * 16] || 256);
  assert.deepEqual(widths.sort((a, b) => a - b), [16, 32, 48, 64, 256]);
});

test('all icons change address together, which is what tells a saved copy to update', () => {
  const versions = new Set(icons.map(icon => new URL(icon.src, 'https://app.test').searchParams.get('v')));
  assert.equal(versions.size, 1);
  assert.ok(!versions.has(null));
});

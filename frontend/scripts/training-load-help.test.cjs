const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const source = fs.readFileSync(path.join(__dirname, '../lib/training-load-help.ts'), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const mod = { exports: {} };
new Function('exports', 'module', code)(mod.exports, mod);
const { TRAINING_LOAD_TERMS, trainingLoadSource } = mod.exports;
test('training-load glossary matches the actual fallback formula and shorter trend window', () => {
  const text = Object.fromEntries(TRAINING_LOAD_TERMS.map(row => [row.term, row.text]));
  assert.match(text.CTL, /exponentially weighted.*42-day time constant/);
  assert.match(text.ATL, /7-day time constant/);
  assert.match(text.TSB, /CTL minus ATL for the same day/);
  assert.match(text.ACWR, /ATL divided by CTL/); assert.match(text.ACWR, /undefined when CTL is zero/);
  assert.match(text['CTL, 28d'], /up to 28 days/); assert.match(text['CTL, 28d'], /at least 14 days/);
  assert.match(text.ACWR, /not a measured injury probability/);
});
test('load values are always described as the app estimate, never Garmin-reported', () => {
  // Garmin shares no fitness or fatigue numbers on this connection.
  for (const source of ['modeled', 'garmin', undefined]) {
    assert.match(trainingLoadSource(source), /Training Lab works these out from the training load Garmin records/);
    assert.match(trainingLoadSource(source), /Days with no recorded activity count as zero/);
    assert.doesNotMatch(trainingLoadSource(source), /Garmin-reported/);
  }
  assert.match(trainingLoadSource('modeled', true), /^Sample data/);
  const component = fs.readFileSync(path.join(__dirname, '../components/TrainingLoadGuide.tsx'), 'utf8');
  assert.doesNotMatch(component, /Garmin-reported/);
  assert.match(fs.readFileSync(path.join(__dirname, '../app/load/page.tsx'), 'utf8'), /Training Lab estimates these from each activity's training load/);
});
test('explainer is inline and keyboard/touch usable on Load, one tap from Today and Coach', () => {
  assert.match(fs.readFileSync(path.join(__dirname, '../app/load/page.tsx'), 'utf8'), /<TrainingLoadGuide source=\{/);
  for (const file of ['app/page.tsx', 'app/coach/page.tsx']) {
    assert.match(fs.readFileSync(path.join(__dirname, '..', file), 'utf8'), /href="\/load"/);
  }
  const component = fs.readFileSync(path.join(__dirname, '../components/TrainingLoadGuide.tsx'), 'utf8');
  assert.match(component, /<details/); assert.match(component, /<summary>/); assert.doesNotMatch(component, /title=/);
  assert.match(component, /Load points are not calories/);
});

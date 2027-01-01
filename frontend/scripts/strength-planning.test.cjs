const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const source = fs.readFileSync(path.join(__dirname, '../lib/plan-draft.ts'), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const moduleValue = { exports: {} };
new Function('exports', 'module', code)(moduleValue.exports, moduleValue);
const { toPlanDraft, planDraftPayload } = moduleValue.exports;
const old = { mileageMiles: null, weekFeel: 'normal', availableDays: ['Tuesday', 'Saturday'], doubleDays: [], note: '' };

test('legacy saved preferences load without opting into strength', () => {
  const draft = toPlanDraft(old);
  assert.equal(draft.strengthSessions, 0);
  assert.deepEqual(draft.runDayMiles, {});
  assert.deepEqual(draft.fullRestDays, []);
  assert.equal(draft.mileage, '');
});
test('run distances and strength preferences roundtrip', () => {
  const preferences = { ...old, runDayMiles: { Tuesday: .5, Saturday: 8 }, fullRestDays: ['Sunday'], strengthSessions: 2, strengthEquipment: 'dumbbells', strengthDays: [], runWorkouts: 'easy' };
  assert.deepEqual(planDraftPayload(toPlanDraft(preferences)), preferences);
  const gym = { ...preferences, strengthSessions: 3, strengthEquipment: 'gym', strengthDays: ['Tuesday', 'Thursday'] };
  assert.deepEqual(planDraftPayload(toPlanDraft(gym)), gym);
});
test('older saved strength settings still load and save with the same meaning', () => {
  const saved = { ...old, strengthSessions: 1, strengthEquipment: 'bodyweight' };
  const payload = planDraftPayload(toPlanDraft(saved));
  assert.equal(payload.strengthSessions, 1); assert.equal(payload.strengthEquipment, 'bodyweight');
  assert.deepEqual(payload.strengthDays, []);
});
test('lifting days never include a full rest day and session counts match the backend range', () => {
  const draft = toPlanDraft({ ...old, strengthSessions: 2, strengthDays: ['Sunday', 'Tuesday'] });
  draft.fullRestDays = ['Sunday'];
  assert.deepEqual(planDraftPayload(draft).strengthDays, ['Tuesday']);
  for (const bad of [-1, 4, 1.5, NaN]) {
    const d = toPlanDraft(old); d.strengthSessions = bad;
    assert.throws(() => planDraftPayload(d), /0 to 3 strength sessions/);
  }
  const { STRENGTH_MAX_SESSIONS, STRENGTH_EQUIPMENT, STRENGTH_DEFAULT_SESSIONS } = moduleValue.exports;
  assert.equal(STRENGTH_MAX_SESSIONS, 3); assert.equal(STRENGTH_DEFAULT_SESSIONS, 2);
  assert.deepEqual(STRENGTH_EQUIPMENT, ['bodyweight', 'dumbbells', 'gym']);
  const types = fs.readFileSync(path.join(__dirname, '../lib/types.ts'), 'utf8');
  assert.match(types, /StrengthEquipment = "bodyweight" \| "dumbbells" \| "gym"/);
  assert.match(types, /strengthDays\?: string\[\]/);
});
test('switching a run to rest removes its payload distance and doubles', () => {
  const draft = toPlanDraft({ ...old, runDayMiles: { Tuesday: 4 }, doubleDays: ['Tuesday'] });
  draft.availableDays = ['Saturday']; draft.fullRestDays = ['Tuesday'];
  const payload = planDraftPayload(draft);
  assert.deepEqual(payload.runDayMiles, {}); assert.deepEqual(payload.doubleDays, []);
  assert.deepEqual(payload.fullRestDays, ['Tuesday']);
});
test('invalid distances and overcommitted totals do not save', () => {
  for (const distance of ['0', '-1', '21', 'Infinity', 'NaN']) {
    const draft = toPlanDraft(old); draft.runDayMiles.Tuesday = distance;
    assert.throws(() => planDraftPayload(draft), /Tuesday/);
  }
  const draft = toPlanDraft(old); draft.mileage = '3'; draft.runDayMiles.Tuesday = '4';
  assert.throws(() => planDraftPayload(draft), /exceed the weekly goal/);
});
test('weekly schedule preserves strength and run details while preferences remain editable', () => {
  const schedule = fs.readFileSync(path.join(__dirname, '../components/WeekSchedule.tsx'), 'utf8');
  for(const field of ['durationMinutes','exercises','workoutSteps','safetyNote','warmupSteps','e.why','e.effort','restLabel(e.restSeconds)'])assert.ok(schedule.includes(field), field);
  // A run plus a lift reads as both in the row: title and two figures.
  assert.match(schedule, /both\?`\$\{main\.title\} \+ \$\{lift!\.title\}`/);
  assert.match(schedule, /schedule-figure is-dual/);
  const lanes=fs.readFileSync(path.join(__dirname, '../components/TrainingLine.tsx'),'utf8');
  assert.match(fs.readFileSync(path.join(__dirname, '../components/WeekLanes.tsx'),'utf8'), /<TrainingLine/);
  assert.match(lanes, /lane-lift\$\{lift \? " is-on" : ""\}/);
  const editor=fs.readFileSync(path.join(__dirname, '../components/PlanEditor.tsx'),'utf8');
  assert.match(editor, /fieldset disabled={!draft \|\| busy}/);
  for (const label of ['No equipment', 'Dumbbells at home', 'Full gym', '3 a week (third is light)', 'Preferred lifting days']) assert.ok(editor.includes(label), label);
});
test('lifting layout never puts grid or flex on a list item that holds text', () => {
  const css = fs.readFileSync(path.join(__dirname, '../app/lab.css'), 'utf8');
  const start = css.indexOf('Plan: strength training');
  assert.ok(start > 0);
  for (const rule of css.slice(start).replace(/\/\*[\s\S]*?\*\//g, '').split('}')) {
    const [selector, body = ''] = rule.split('{');
    if (/display:\s*(grid|flex|inline-flex)/.test(body)) assert.doesNotMatch(selector, /(^|[\s,>])(li|p|summary|label)(?![\w-])/, selector.trim());
  }
});
test('meal ideas are collapsed, clearly illustrative, and not saved or sent', () => {
  const ideas = fs.readFileSync(path.join(__dirname, '../components/TrainingFuelIdeas.tsx'), 'utf8');
  assert.match(ideas, /<details>/); assert.doesNotMatch(ideas, /<details open/);
  for (const label of ['Everyday training', 'Easy run day', 'Long or demanding run', 'Strength day', 'Rest day']) assert.ok(ideas.includes(label));
  assert.match(ideas, /not meals you logged/); assert.match(ideas, /not calorie or macro targets/);
  assert.doesNotMatch(ideas, /fetch\(|postJson|localStorage/);
});

function editorHarness(send) {
  const vm = require('node:vm');
  const slots = []; let index = 0, effects = [], props;
  const calls = [];
  const react = {
    useState(initial) { const i = index++; if (!(i in slots)) slots[i] = initial; return [slots[i], value => { slots[i] = typeof value === 'function' ? value(slots[i]) : value; }]; },
    useRef(initial) { const i = index++; return slots[i] ||= { current: initial }; },
    useEffect(effect, dependencies) { const i = index++; const old = slots[i]; if (!old || old.some((value, j) => value !== dependencies[j])) { slots[i] = dependencies; effects.push(effect); } },
  };
  const jsx = (type, props) => ({ type, props });
  const module = { exports: {} };
  const data = { preferences: old, assessment: '', goalLine: '', prComparison: {}, weekStart: '2026-11-02', targetMiles: 0, loggedMiles: 0, plannedRunMiles: 0, days: [] };
  props = { data, source: 'api' };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(__dirname, '../components/PlanEditor.tsx'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 } }).outputText, {
    module, exports: module.exports, Event, window: { dispatchEvent() {} },
    require(name) {
      if (name === 'react') return react;
      if (name === 'next/link') return 'a';
      if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx };
      if (name === '@/lib/plan-draft') return moduleValue.exports;
      if (name === '@/lib/api') return { postJson: async (...args) => { calls.push(args); return send ? { ...data, ...await send(...args) } : { ...data, preferences: args[1] }; } };
      if (name === '@/lib/format') return { km: String, miles: String, shortDate: String };
      if (name === '@/lib/chart-data') return {dayShift:()=> '2026-11-08'};
      if (name === './WeekSchedule') return {};
      if (name === './WeekLanes') return {};
      if (name.endsWith('.css') || name.startsWith('@/components/')) return {};
      return require(name);
    },
  });
  function render() { index = 0; effects = []; const tree = module.exports.PlanEditor(props); effects.forEach(effect => effect()); return tree; }
  function find(node, predicate) { if (Array.isArray(node)) { for (const child of node) { const found = find(child, predicate); if (found) return found; } return; } if (!node || typeof node !== 'object') return; if (predicate(node)) return node; return find(node.props?.children, predicate); }
  render();
  return { calls, render, find: predicate => find(render(), predicate), refresh: data => { props = { ...props, data }; render(); }, text: () => JSON.stringify(render()) };
}
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise(resolve => setImmediate(resolve)); };

test('editing a distance stays local until Save and duplicate saves collapse', async () => {
  let finish;
  const harness = editorHarness((path, payload) => new Promise(resolve => { finish = () => resolve({ preferences: payload, days: [], prComparison: {} }); }));
  harness.find(n => n.props?.['aria-label'] === 'Tuesday run miles').props.onChange({ target: { value: '3' } });
  assert.equal(harness.calls.length, 0);
  const form = harness.find(n => n.type === 'form');
  const first = form.props.onSubmit({ preventDefault() {} });
  form.props.onSubmit({ preventDefault() {} });
  await settle();
  assert.equal(harness.calls.length, 1);
  assert.equal(harness.calls[0][1].runDayMiles.Tuesday, 3);
  assert.equal(harness.find(n => n.type === 'fieldset' && n.props.className === 'plan-fields').props.disabled, true);
  finish(); await first;
  assert.match(harness.text(), /Saved weekly preferences/);
});

test('save failure keeps edits and discard returns to saved preferences', async () => {
  const harness = editorHarness(async () => { throw new Error('Synthetic network failure'); });
  harness.find(n => n.props?.['aria-label'] === 'Tuesday run miles').props.onChange({ target: { value: '4' } });
  await harness.find(n => n.type === 'form').props.onSubmit({ preventDefault() {} });
  assert.match(harness.text(), /Your edits are still here/);
  assert.equal(harness.find(n => n.props?.['aria-label'] === 'Tuesday run miles').props.value, '4');
  harness.find(n => n.type === 'button' && n.props.children === 'Discard edits').props.onClick();
  assert.equal(harness.find(n => n.props?.['aria-label'] === 'Tuesday run miles').props.value, '');
});

test('background refresh never overwrites an unsaved schedule', () => {
  const harness = editorHarness();
  harness.find(n => n.props?.id === 'plan-mode-Tuesday').props.onChange({ target: { value: 'rest' } });
  harness.refresh({ preferences: { ...old, availableDays: ['Tuesday'] }, prComparison: {}, days: [] });
  assert.equal(harness.find(n => n.props?.id === 'plan-mode-Tuesday').props.value, 'rest');
  assert.match(harness.text(), /Unsaved changes/);
});

const offerButton = (harness, label) => harness.find(n => n.type === 'button' && n.props.children === label);

test('strength offer shows when saved lifting is off and one tap saves only the strength change', async () => {
  const harness = editorHarness();
  assert.match(harness.text(), /Add strength training to your week/);
  await offerButton(harness, 'At a gym').props.onClick();
  await settle();
  assert.equal(harness.calls.length, 1);
  assert.equal(harness.calls[0][0], '/plan');
  const sent = harness.calls[0][1];
  assert.equal(sent.strengthSessions, 2); assert.equal(sent.strengthEquipment, 'gym');
  assert.deepEqual(sent.availableDays, old.availableDays); assert.equal(sent.mileageMiles, old.mileageMiles);
  assert.doesNotMatch(harness.text(), /Add strength training to your week/);
  assert.match(harness.text(), /Strength is on/);
});

test('strength offer joins unsaved edits instead of saving them by surprise', async () => {
  const harness = editorHarness();
  harness.find(n => n.props?.['aria-label'] === 'Tuesday run miles').props.onChange({ target: { value: '5' } });
  await offerButton(harness, 'Dumbbells at home').props.onClick();
  await settle();
  assert.equal(harness.calls.length, 0);
  assert.match(harness.text(), /Added to your unsaved schedule changes/);
  await harness.find(n => n.type === 'form').props.onSubmit({ preventDefault() {} });
  assert.equal(harness.calls[0][1].strengthSessions, 2);
  assert.equal(harness.calls[0][1].strengthEquipment, 'dumbbells');
  assert.equal(harness.calls[0][1].runDayMiles.Tuesday, 5);
});

test('a failed strength offer changes nothing and saved lifting hides the offer', async () => {
  const failing = editorHarness(async () => { throw new Error('Synthetic network failure'); });
  await offerButton(failing, 'No equipment').props.onClick();
  await settle();
  assert.match(failing.text(), /Nothing was changed/);
  assert.match(failing.text(), /Add strength training to your week/);
  const on = editorHarness();
  on.refresh({ preferences: { ...old, strengthSessions: 2, strengthEquipment: 'gym' }, prComparison: {}, days: [], weekStart: '2026-11-02',
    strengthPlan: { requested: 2, scheduled: 1, equipment: 'gym', notes: [], phase: 'build', blockWeek: 2, phaseLabel: 'Week 2 of 4: one more set on the main lifts.',
      days: [{ date: '2026-11-04', weekday: 'Wednesday', title: 'Lower-body strength', placement: 'after-easy-run', durationMinutes: 35 }] } });
  assert.doesNotMatch(on.text(), /Add strength training to your week/);
  assert.match(on.text(), /Lifting this week/);
  assert.match(on.text(), /after your easy run/);
});

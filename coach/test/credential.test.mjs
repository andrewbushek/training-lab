import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createCoach, readConfig } from '../src/coach.mjs';

const KEY = 'mock-api-key-never-real';
const question = { question: 'How should I train today?', context: {} };
const laptop = { COACH_ENABLED: 'true', ANTHROPIC_API_KEY: ` ${KEY}\n` };
const answers = seen => ({ loadQuery: async () => ({ options }) => { seen.push(options.env); return (async function* () { yield { type: 'result', subtype: 'success', is_error: false, result: 'Easy today.' }; })(); } });

test('on a laptop, a key from the shell is enough', async () => {
  const seen = [], config = readConfig(laptop);
  assert.equal(config.enabled && config.local, true);
  const coach = createCoach({ config, runtimeEnv: laptop, ...answers(seen) });
  assert.equal((await coach(question)).answer, 'Easy today.');
  assert.equal(seen[0].ANTHROPIC_API_KEY, KEY);
});

test('on Cloud Run the key only comes from Secret Manager', async () => {
  const cloud = { ...laptop, K_SERVICE: 'coach' };
  assert.deepEqual([readConfig(cloud).enabled, readConfig(cloud).local], [false, false]);
  const seen = [], config = readConfig({ ...cloud, COACH_SECRET_PROJECT: 'example-test', COACH_SECRET: 'coach' });
  const coach = createCoach({ config, runtimeEnv: cloud, readSecret: async () => 'mock-key-from-secret-manager', ...answers(seen) });
  await coach(question);
  assert.equal(seen[0].ANTHROPIC_API_KEY, 'mock-key-from-secret-manager');
});

test('without a key, or not switched on, Coach stays off', async () => {
  for (const env of [{}, { COACH_ENABLED: 'true' }, { COACH_ENABLED: 'true', ANTHROPIC_API_KEY: '  ' }, { ANTHROPIC_API_KEY: KEY }]) {
    assert.equal(readConfig(env).enabled, false);
    await assert.rejects(createCoach({ config: readConfig(env), loadQuery: async () => assert.fail('must not load') })(question), error => error.status === 503);
  }
});

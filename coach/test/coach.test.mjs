import { test } from 'node:test';
import assert from 'node:assert/strict';
import { access } from 'node:fs/promises';
import { CoachError, createCoach, readConfig, readSecretVersion, validateInput } from '../src/coach.mjs';
import { CREDENTIAL } from '../src/credential.mjs';
import { makeServer } from '../src/server.mjs';

const input = { question: 'How should I train today?', context: { recovery: { sleepHours: 7.2 }, recentActivities: [] } };
const config = { enabled: true, secretVersion: 'projects/example-test/secrets/coach/versions/latest', timeoutMs: 1000, maxConcurrency: 1 };
const token = 'mock-credential-never-real';
const CREDENTIALS = ['ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN'];
function mockCoach(query, overrides = {}) {
  return createCoach({ config, readSecret: async name => { assert.equal(name, config.secretVersion); return token; },
    loadQuery: async () => query, runtimeEnv: { PATH: process.env.PATH, K_SERVICE: 'coach', GOOGLE_APPLICATION_CREDENTIALS: 'must-not-inherit',
      ...Object.fromEntries(CREDENTIALS.map(name => [name, 'must-not-inherit'])),
      ANTHROPIC_BASE_URL: 'https://must-not-inherit.invalid', CLAUDE_CONFIG_DIR: 'must-not-inherit' }, ...overrides });
}
const success = answer => (async function* () { yield { type: 'result', subtype: 'success', is_error: false, result: answer }; })();

test('Secret Manager reader uses only configured secret version with bounded RPC and closes client', async () => {
  let closed = 0;
  const createClient = async () => ({
    accessSecretVersion: async (request, options) => {
      assert.deepEqual(request, { name: config.secretVersion });
      assert.deepEqual(options, { timeout: 5000 });
      return [{ payload: { data: Buffer.from(token) } }];
    }, close: async () => { closed += 1; },
  });
  assert.equal(await readSecretVersion(config.secretVersion, createClient), token);
  assert.equal(closed, 1);
  await assert.rejects(readSecretVersion(config.secretVersion, async () => ({
    accessSecretVersion: async () => { throw new Error('mock unavailable'); },
    close: async () => { closed += 1; },
  })));
  assert.equal(closed, 2);
});

test('disabled and incomplete config fail closed before accessing secrets or SDK', async () => {
  assert.equal(readConfig({}).enabled, false);
  assert.equal(readConfig({ COACH_ENABLED: 'true' }).enabled, false);
  assert.equal(readConfig({ COACH_ENABLED: 'true', COACH_SECRET_PROJECT: 'example-test', COACH_SECRET: 'coach' }).enabled, true);
  assert.equal(readConfig({ COACH_ENABLED: 'true', COACH_SECRET_PROJECT: 'example-test', COACH_SECRET: '../coach' }).enabled, false);
  let touched = false;
  const answer = createCoach({ config: readConfig({}), readSecret: async () => { touched = true; },
    loadQuery: async () => { touched = true; } });
  await assert.rejects(answer(input), error => error.status === 503);
  assert.equal(touched, false);
});

test('system prompt lists the lifting preference keys and ranges the planner validates', async () => {
  let options;
  const answer = mockCoach(args => { options = args.options; return success('ok'); });
  await answer(input);
  const prompt = options.systemPrompt;
  assert.match(prompt, /strengthSessions \(0\.\.3;/);
  assert.match(prompt, /strengthEquipment \(bodyweight\/dumbbells\/gym\)/);
  assert.match(prompt, /strengthDays \(weekday array/);
  assert.match(prompt, /never the day before the long run or a hard session/);
  assert.doesNotMatch(prompt, /strengthSessions \(0\.\.2\)/);
});

test('chat and the season planner train for the race course they are given and never invent one', async () => {
  const { SEASON_PROMPT } = await import('../src/coach.mjs');
  let chat = '';
  await mockCoach(({ options }) => { chat = options.systemPrompt; return success('ok'); })(input);
  for (const prompt of [chat, SEASON_PROMPT]) {
    for (const key of ['climbs', 'startMile', 'climbFt', 'gradePct', 'loops', 'trainingClimbFtPerMile']) assert.ok(prompt.includes(key), key);
    assert.match(prompt, /Never (add course details|describe anything about the course) that (are|is) not in context/);
    assert.match(prompt, /so never add or repeat (one|a climb)/);
  }
  assert.match(chat, /If neither primaryRace nor its legs has a course, say the app does not have one/);
  assert.match(SEASON_PROMPT, /Without a course, do not guess what it is like/);
});

test('one named credential only, isolated config, no tools, no sessions; removes temporary directory', async () => {
  let options;
  const answer = mockCoach(args => { options = args.options; assert.deepEqual(JSON.parse(args.prompt), input); return success('A short easy run may fit.'); });
  assert.deepEqual(await answer(input), { answer: 'A short easy run may fit.', model: 'sonnet' });
  assert.equal(options.env[CREDENTIAL], token);
  for (const key of [...CREDENTIALS.filter(name => name !== CREDENTIAL), 'ANTHROPIC_BASE_URL', 'GOOGLE_APPLICATION_CREDENTIALS'])
    assert.equal(options.env[key], undefined);
  assert.equal(options.env.HOME, options.cwd);
  assert.equal(options.env.CLAUDE_CONFIG_DIR, options.cwd);
  assert.deepEqual(options.settingSources, []);
  assert.deepEqual(options.tools, []);
  assert.deepEqual(options.allowedTools, []);
  assert.deepEqual(options.mcpServers, {});
  assert.equal(options.strictMcpConfig, true);
  assert.equal(options.persistSession, false);
  assert.equal(options.maxTurns, 2);
  assert.equal(options.effort, 'low'); // chat favours a quick reply; see createSeasonPlanner / createRunReader
  assert.deepEqual(await options.canUseTool('Bash', { command: 'anything' }), { behavior: 'deny', message: 'All tools are disabled.' });
  assert.equal(options.abortController.signal.aborted, true);
  await assert.rejects(access(options.cwd));
});

test('request bounds reject before token access', async () => {
  for (const value of [null, {}, { ...input, question: 'x'.repeat(6001) }, { ...input, context: [] },
    { ...input, extra: true }, { ...input, context: { value: 'x'.repeat(8001) } },
    { ...input, context: JSON.parse('{"__proto__":{}}') },
    { ...input, context: { value: Array(2001).fill(0) } },
    { ...input, context: { a: { a: { a: { a: { a: { a: { a: { a: { a: 1 } } } } } } } } } },
    { ...input, context: Object.fromEntries(Array.from({ length: 10 }, (_, i) => [`key${i}`, 'x'.repeat(7000)])) }])
    assert.throws(() => validateInput(value), CoachError);
  let touched = false;
  await assert.rejects(mockCoach(() => {}, { readSecret: async () => { touched = true; } })({ ...input, question: '' }), error => error.status === 400);
  assert.equal(touched, false);
});

test('trims whitespace around the credential before passing it to the SDK', async () => {
  let received;
  const answer = mockCoach(args => {
    received = args.options.env[CREDENTIAL];
    return success('Use an easy day.');
  }, { readSecret: async () => ` \t\r\n${token}\r\n ` });
  assert.deepEqual(await answer(input), { answer: 'Use an easy day.', model: 'sonnet' });
  assert.equal(received, token);
});

for (const [label, rawToken] of [
  ['null', null], ['undefined', undefined], ['non-string', 123], ['empty', ''],
  ['only whitespace', ' \t\r\n '], ['internal space', 'bad token'],
  ['internal tab', 'bad\ttoken'], ['internal newline', 'bad\ntoken'],
  ['oversized token', 'x'.repeat(16385)],
  ['oversized before trimming', `${' '.repeat(16385 - token.length)}${token}`],
]) {
  test(`rejects ${label} credential before loading the SDK`, async () => {
    let loaded = false;
    const answer = mockCoach(() => assert.fail('SDK must not run'), {
      readSecret: async () => rawToken,
      loadQuery: async () => { loaded = true; assert.fail('SDK must not load'); },
    });
    await assert.rejects(answer(input), error => error.status === 503 && error.message === 'Coach is unavailable.');
    assert.equal(loaded, false);
  });
}

test('accepts a raw token at the size limit after trimming', async () => {
  const answer = mockCoach(args => {
    assert.equal(args.options.env[CREDENTIAL], token);
    return success('Use an easy day.');
  }, { readSecret: async () => `${' '.repeat(16384 - token.length)}${token}` });
  assert.equal((await answer(input)).answer, 'Use an easy day.');
});

test('blocks echo of the normalized token without exposing credential details', async () => {
  let queried = false;
  const answer = mockCoach(args => {
    queried = true;
    assert.equal(args.options.env[CREDENTIAL], token);
    return success(`Accidental credential echo: ${token}`);
  }, { readSecret: async () => ` \r\n${token}\t ` });
  await assert.rejects(answer(input), error => error.status === 502
    && error.message === 'Coach could not answer. Please try again.' && !error.message.includes(token));
  assert.equal(queried, true);
});

test('never falls back after a missing, internally spaced, or inaccessible credential', async () => {
  for (const readSecret of [async () => '', async () => 'bad token', async () => { throw new Error('sensitive token'); }]) {
    let queried = false;
    await assert.rejects(mockCoach(() => { queried = true; }, { readSecret })(input), error => !error.message.includes('sensitive'));
    assert.equal(queried, false);
  }
});

test('inference failures, excessive output, and accidental credential echo are generic', async () => {
  const streams = [
    () => { throw new Error(`SDK stderr ${token}`); },
    () => success(token), () => success('x'.repeat(12001)), () => success(''),
    () => (async function* () { yield { type: 'assistant', error: token }; })(),
    () => (async function* () { yield { type: 'result', subtype: 'error_during_execution', errors: [token] }; })(),
  ];
  for (const stream of streams) await assert.rejects(mockCoach(stream)(input), error => error.status === 502 && !error.message.includes(token));
});

test('deadline aborts, closes SDK and releases concurrency', async () => {
  let options, closed = false;
  const answer = mockCoach(args => {
    options = args.options;
    return { [Symbol.asyncIterator]() { return this; }, next: () => new Promise(() => {}), close: () => { closed = true; } };
  }, { config: { ...config, timeoutMs: 20 } });
  const pending = answer(input);
  await assert.rejects(answer(input), error => error.status === 429);
  await assert.rejects(pending, error => error.status === 504);
  assert.equal(options.abortController.signal.aborted, true);
  assert.equal(closed, true);
  await assert.rejects(answer(input), error => error.status === 504);
});

test('deadline also bounds Secret Manager access', async () => {
  const answer = mockCoach(() => { assert.fail('SDK should not load'); }, {
    config: { ...config, timeoutMs: 10 }, readSecret: () => new Promise(() => {}) });
  await assert.rejects(answer(input), error => error.status === 504);
});

test('HTTP contract, bounded body, no CORS, and constant error bodies', async () => {
  const server = makeServer({ answer: mockCoach(() => success('Use an easy day.')) });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const url = `http://127.0.0.1:${server.address().port}`;
  try {
    assert.deepEqual(await (await fetch(`${url}/health`)).json(), { ok: true });
    const response = await fetch(`${url}/coach`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('access-control-allow-origin'), null);
    assert.equal(response.headers.get('cache-control'), 'no-store');
    assert.deepEqual(await response.json(), { answer: 'Use an easy day.', model: 'sonnet' });
    assert.equal((await fetch(`${url}/coach`, { method: 'POST', body: '{}' })).status, 415);
    assert.equal((await fetch(`${url}/coach`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: 'invalid' })).status, 400);
    assert.equal((await fetch(`${url}/coach`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: 'x'.repeat(98305) })).status, 413);
    assert.equal((await fetch(`${url}/other`)).status, 404);
  } finally { await new Promise(resolve => server.close(resolve)); }
});

test('season planner uses its own prompt, a longer answer and a longer deadline than chat', async () => {
  const { createSeasonPlanner, SEASON_PROMPT } = await import('../src/coach.mjs');
  let seen;
  const long = JSON.stringify({ summary: 'x'.repeat(13000) });
  const plan = createSeasonPlanner({ config, readSecret: async () => token,
    loadQuery: async () => args => { seen = args.options; return success(long); }, runtimeEnv: { PATH: process.env.PATH } });
  const result = await plan({ question: 'Write the season plan to race day.', context: { weekStarts: ['2026-11-23'] } });
  assert.equal(result.answer, long); // longer than a chat reply may be
  assert.equal(seen.systemPrompt, SEASON_PROMPT);
  assert.equal(seen.env.CLAUDE_CODE_MAX_OUTPUT_TOKENS, '8000');
  assert.ok(Number(seen.env.API_TIMEOUT_MS) > 60000);
  assert.deepEqual(seen.tools, []);
  // Chat keeps its tighter limits.
  await assert.rejects(mockCoach(() => success(long))(input), { status: 502 });
});

test('season route reaches the season planner and nothing else', async () => {
  const calls = [];
  const server = makeServer({ answer: async () => { calls.push('chat'); return { answer: 'chat', model: 'sonnet' }; },
    analyze: async () => { calls.push('meal'); return {}; }, season: async value => { calls.push('season'); return { answer: '{}', model: 'sonnet', seen: value.question }; } });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const response = await fetch(`http://127.0.0.1:${server.address().port}/season`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: 'Write it.', context: {} }) });
    assert.equal(response.status, 200);
    assert.equal((await response.json()).seen, 'Write it.');
    assert.deepEqual(calls, ['season']);
  } finally { await new Promise(resolve => server.close(resolve)); }
});

test('the credential is read once per cache window, and re-read after a failure', async () => {
  let reads = 0, clock = 0, fail = false;
  const timings = [];
  const coach = createCoach({ config, readSecret: async () => { reads += 1; return token; }, now: () => clock,
    loadQuery: async () => () => fail ? (async function* () { yield { type: 'result', subtype: 'error', is_error: true }; })()
      : (async function* () { yield { type: 'result', subtype: 'success', is_error: false, result: 'Easy day.', duration_api_ms: 812.4, ttft_ms: 300 }; })(),
    runtimeEnv: { PATH: process.env.PATH }, onTiming: value => timings.push(value) });
  await coach(input); await coach(input);
  assert.equal(reads, 1);
  clock += 11 * 60 * 1000;
  await coach(input);
  assert.equal(reads, 2); // the cache window passed
  fail = true;
  await assert.rejects(coach(input), { status: 502 });
  fail = false;
  await coach(input);
  assert.equal(reads, 3); // a failure drops the cached token
  assert.deepEqual(Object.keys(timings[0]).sort(), ['answerChars', 'apiMs', 'firstTokenMs', 'label', 'secretMs', 'totalMs']);
  assert.equal(timings[0].apiMs, 812);
  assert.ok(!JSON.stringify(timings).includes(token) && !JSON.stringify(timings).includes('Easy day'));
});

test('chat uses light reasoning; season plans and run reads keep fuller reasoning', async () => {
  const { createSeasonPlanner, createRunReader } = await import('../src/coach.mjs');
  const seen = {};
  const spy = name => ({ config, readSecret: async () => token, runtimeEnv: { PATH: process.env.PATH },
    loadQuery: async () => args => { seen[name] = args.options.effort; return success('{"ok":true}'); } });
  await createCoach(spy('chat'))(input);
  await createSeasonPlanner(spy('season'))(input);
  await createRunReader(spy('runs'))(input);
  assert.deepEqual(seen, { chat: 'low', season: 'medium', runs: 'medium' });
});

test('runs route reaches the run reader with its own prompt', async () => {
  const { RUN_PROMPT, createRunReader } = await import('../src/coach.mjs');
  let prompt;
  const reader = createRunReader({ config, readSecret: async () => token, runtimeEnv: { PATH: process.env.PATH },
    loadQuery: async () => args => { prompt = args.options.systemPrompt; return success('{"runs":[]}'); } });
  const server = makeServer({ answer: async () => ({ answer: 'chat' }), analyze: async () => ({}), season: async () => ({ answer: 'season' }), runs: reader });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const response = await fetch(`http://127.0.0.1:${server.address().port}/runs`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: 'Say what each run was.', context: { runs: [] } }) });
    assert.equal(response.status, 200);
    assert.equal((await response.json()).answer, '{"runs":[]}');
    assert.equal(prompt, RUN_PROMPT);
  } finally { await new Promise(resolve => server.close(resolve)); }
});

test('brief and review routes reach their own writers with their own prompts', async () => {
  const { BRIEF_PROMPT, REVIEW_PROMPT, createBriefWriter, createWeekReviewer } = await import('../src/coach.mjs');
  const seen = {};
  const spy = name => ({ config, readSecret: async () => token, runtimeEnv: { PATH: process.env.PATH },
    loadQuery: async () => args => { seen[name] = args.options; return success(`{"from":"${name}"}`); } });
  const calls = [];
  const server = makeServer({ answer: async () => { calls.push('chat'); return { answer: 'chat', model: 'sonnet' }; },
    analyze: async () => ({}), season: async () => ({ answer: 'season' }), runs: async () => ({ answer: 'runs' }),
    brief: createBriefWriter(spy('brief')), review: createWeekReviewer(spy('review')) });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const post = path => fetch(`http://127.0.0.1:${server.address().port}${path}`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: 'Write it.', context: { brief: { today: '2026-12-10' } } }) });
    assert.equal((await (await post('/brief')).json()).answer, '{"from":"brief"}');
    assert.equal((await (await post('/review')).json()).answer, '{"from":"review"}');
    assert.equal((await post('/constructor')).status, 404);
    assert.equal((await post('/__proto__')).status, 404);
    assert.deepEqual(calls, []);
  } finally { await new Promise(resolve => server.close(resolve)); }
  assert.equal(seen.brief.systemPrompt, BRIEF_PROMPT);
  assert.equal(seen.review.systemPrompt, REVIEW_PROMPT);
  assert.equal(seen.brief.effort, 'low');
  assert.equal(seen.review.effort, 'medium');
  // Same locked-down call as every other Coach job: no tools, nothing saved.
  for (const options of [seen.brief, seen.review]) {
    assert.deepEqual(options.tools, []);
    assert.equal(options.persistSession, false);
  }
});

test('chat receives actual interval evidence and recovery guidance independently of average pace', async () => {
  let captured;
  const answer = mockCoach(args => { captured=args; return success('Synthetic reply'); });
  await answer({ question:'Can I do another workout?', context:{recentActivities:[{date:'2026-12-22',sport:'running',pacePerKmSeconds:314,hard:true,actualSession:{structure:'repeated-fast-segments',intervalCount:3,workMinutes:30,hard:true}}]} });
  assert.match(captured.options.systemPrompt,/Unknown effort is not easy/);
  assert.match(captured.options.systemPrompt,/at least one intervening easy\/rest day/);
  assert.match(captured.options.systemPrompt,/do not impose a blanket ban/);
  assert.match(captured.prompt,/repeated-fast-segments/);
});

test('run reader can return unknown rather than defaulting missing evidence to easy', async () => {
  const {RUN_PROMPT,BRIEF_PROMPT,REVIEW_PROMPT}=await import('../src/coach.mjs');
  assert.match(RUN_PROMPT,/"unknown"/);
  assert.match(RUN_PROMPT,/Averages alone cannot establish easy/);
  for(const prompt of [RUN_PROMPT,BRIEF_PROMPT,REVIEW_PROMPT]) assert.match(prompt,/planned workout is corroboration only/);
});

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createMealAnalyzer, validateMeal, mealPrompt } from '../src/meals.mjs';
const input = { photos: [{ mediaType: 'image/jpeg', data: Buffer.from([255,216,255,0]).toString('base64') }], caption: 'Synthetic lunch' };
const result = { calories: 600, caloriesLow: 400, caloriesHigh: 900, proteinG: 30, carbsG: 70, fatG: 20, explanation: 'Portion and oil uncertain.' };
function analyzer(value, inspect = () => {}) {
  return createMealAnalyzer({ config: { enabled: true, secretVersion: 'mock', timeoutMs: 1000, maxConcurrency: 1 },
    readSecret: async () => 'mock-secret', loadQuery: async () => args => (async function* () {
      await inspect(args); yield { type: 'result', subtype: 'success', result: JSON.stringify(value) };
    })() });
}
test('images use SDK multimodal blocks, no URLs or tools, strict nutrition output', async () => {
  assert.deepEqual(await analyzer(result, async args => {
    const messages = []; for await (const message of args.prompt) messages.push(message);
    assert.equal(messages[0].message.content[0].type, 'image');
    assert.deepEqual(args.options.tools, []); assert.equal(args.options.persistSession, false);
    assert.match(args.options.systemPrompt, /Do not double count/);
  })(input), result);
});
test('rejects missing, oversized, non-image and too many photos before calling provider', () => {
  for (const bad of [{...input, photos: [], caption:'   '}, {...input, photos: Array(4).fill(input.photos[0])}, {...input, caption:'a'.repeat(4001)}, {...input, photos:[{mediaType:'audio/webm', data:'abcd'}]}])
    assert.throws(() => validateMeal(bad));
});
test('rejects negative, out-of-range, contradictory, missing and nonfood responses', async () => {
  for (const bad of [{...result, calories:-1}, {...result, calories:10001}, {...result, caloriesLow:700}, {...result, carbsG:null}, {error:'No food'}, {...result, calories:1.2}])
    await assert.rejects(analyzer(bad)(input), error => error.status === 502);
});

test("text-only meals produce a text-only prompt", async()=>{ const value=validateMeal({photos:[],caption:"Two eggs"}); const events=[]; for await (const event of mealPrompt(value)) events.push(event); assert.equal(events[0].message.content.length,1); assert.equal(events[0].message.content[0].type,"text"); });

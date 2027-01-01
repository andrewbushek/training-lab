const test = require('node:test');
const assert = require('node:assert/strict');
const { validateBuildConfig, REQUIRED } = require('./build-config.cjs');
const valid = { NEXT_PUBLIC_FIREBASE_API_KEY: 'sample-public-key', NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN: 'sample.firebaseapp.com', NEXT_PUBLIC_FIREBASE_PROJECT_ID: 'sample', NEXT_PUBLIC_API_BASE: 'https://sample.gateway.dev' };
test('accepts complete public build configuration', () => assert.doesNotThrow(() => validateBuildConfig(valid)));
for (const name of REQUIRED) test(`rejects missing ${name} before static export`, () => {
  const env = {...valid}; delete env[name];
  assert.throws(() => validateBuildConfig(env), new RegExp(name));
  assert.throws(() => validateBuildConfig({...valid, [name]: ' '}), new RegExp(name));
});
test('rejects invalid API origins without echoing their values', () => {
  for (const value of ['http://sample.test', '/api', 'https://user:password@sample.test', 'https://sample.test/api', 'https://sample.test?key=secret']) {
    assert.throws(() => validateBuildConfig({...valid, NEXT_PUBLIC_API_BASE:value}), error => /HTTPS origin/.test(error.message) && !error.message.includes(value));
  }
});
test('rejects whitespace, invalid auth hostname, and preview production configuration', () => {
  assert.throws(() => validateBuildConfig({...valid, NEXT_PUBLIC_FIREBASE_API_KEY: ' key '}), /whitespace/);
  assert.throws(() => validateBuildConfig({...valid, NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN:'https://sample.firebaseapp.com'}), /hostname/);
  assert.throws(() => validateBuildConfig({...valid, NEXT_PUBLIC_LOCAL_PREVIEW:'1'}), /Disable/);
});

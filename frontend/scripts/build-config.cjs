const REQUIRED = [
  'NEXT_PUBLIC_FIREBASE_API_KEY',
  'NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN',
  'NEXT_PUBLIC_FIREBASE_PROJECT_ID',
  'NEXT_PUBLIC_API_BASE',
];

function validateBuildConfig(env) {
  const missing = REQUIRED.filter(name => !env[name]?.trim());
  if (missing.length) throw new Error(`Production build requires ${missing.join(', ')}. Supply public Firebase and API settings before building; static exports cannot read runtime environment variables.`);
  for (const name of REQUIRED) {
    if (env[name] !== env[name].trim()) throw new Error(`${name} must not contain surrounding whitespace.`);
  }
  let api;
  try { api = new URL(env.NEXT_PUBLIC_API_BASE); } catch { throw new Error('NEXT_PUBLIC_API_BASE must be an HTTPS origin.'); }
  if (api.protocol !== 'https:' || api.username || api.password || api.search || api.hash || api.pathname !== '/') {
    throw new Error('NEXT_PUBLIC_API_BASE must be an HTTPS origin without credentials, query, or path.');
  }
  if (!/^[a-z0-9.-]+$/i.test(env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN)) throw new Error('NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN must be a hostname.');
  if (env.NEXT_PUBLIC_LOCAL_PREVIEW === '1') throw new Error('Disable NEXT_PUBLIC_LOCAL_PREVIEW for production builds.');
}
module.exports = { validateBuildConfig, REQUIRED };

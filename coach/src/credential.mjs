// What Coach signs in to Claude with, under the name the Agent SDK reads it by: an Anthropic
// API key from https://platform.claude.com. Anthropic doesn't allow an app to sign other
// people in with their Claude plan, so please keep it an API key if you share your version.
export const CREDENTIAL = 'ANTHROPIC_API_KEY';
// On your own computer it can come from the shell. On Cloud Run it only comes from Secret Manager.
export const localCredential = env => (env.K_SERVICE ? null : env[CREDENTIAL]?.trim() || null);

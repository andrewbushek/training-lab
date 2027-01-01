import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import { createMealAnalyzer } from './meals.mjs';
import { CoachError, createBriefWriter, createCoach, createRunReader, createSeasonPlanner, createWeekReviewer, readConfig } from './coach.mjs';

export function makeServer({ answer = createCoach(), analyze = createMealAnalyzer(), season = createSeasonPlanner(), runs = createRunReader(), brief = createBriefWriter(), review = createWeekReviewer() } = {}) {
  const routes = { '/coach': answer, '/meal-analysis': analyze, '/season': season, '/runs': runs, '/brief': brief, '/review': review };
  const send = (res, status, payload) => {
    res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' });
    res.end(JSON.stringify(payload));
  };
  const server = createServer(async (req, res) => {
    if (req.method === 'GET' && req.url === '/health') return send(res, 200, { ok: true });
    if (req.method !== 'POST' || !Object.hasOwn(routes, req.url)) return send(res, 404, { error: 'Not found.' });
    if (req.headers['content-type']?.split(';')[0].trim().toLowerCase() !== 'application/json')
      return send(res, 415, { error: 'JSON is required.' });
    if (req.headers['content-encoding'] && req.headers['content-encoding'] !== 'identity')
      return send(res, 415, { error: 'Unsupported encoding.' });
    try {
      const chunks = [];
      let length = 0;
      for await (const chunk of req) {
        length += chunk.length;
        if (length > (req.url === '/meal-analysis' ? 6 * 1024 * 1024 : 98304)) return send(res, 413, { error: 'Request is too large.' });
        chunks.push(chunk);
      }
      let input;
      try { input = JSON.parse(Buffer.concat(chunks).toString('utf8')); }
      catch { throw new CoachError(400, 'Invalid JSON.'); }
      return send(res, 200, await routes[req.url](input));
    } catch (error) {
      if (error instanceof CoachError) return send(res, error.status, { error: error.message });
      return send(res, 502, { error: 'Coach could not answer. Please try again.' });
    }
  });
  server.requestTimeout = 15000;
  server.headersTimeout = 10000;
  return server;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = Number(process.env.PORT ?? 8080);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid port.');
  // On a laptop nothing guards this service, so only the laptop itself may reach it.
  makeServer().listen(port, readConfig().local ? '127.0.0.1' : '0.0.0.0');
}

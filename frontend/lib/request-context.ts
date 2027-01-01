// Device-reported IANA zone only; no location lookup or GPS access.
export function requestPath(path: string, now = new Date()): string {
  const [base, query = ''] = path.split('?');
  const params = new URLSearchParams(query);
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone) {
      params.set('clientTimezone', zone);
      params.set('clientDay', new Intl.DateTimeFormat('en-CA', {timeZone:zone, year:'numeric',month:'2-digit',day:'2-digit'}).format(now));
    }
  } catch { /* Server falls back to saved profile timezone, then UTC. */ }
  return base + (params.size ? '?' + params.toString() : '');
}

export async function withDeadline<T>(work: (signal: AbortSignal) => Promise<T>, milliseconds: number): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout>;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => { controller.abort(); reject(new Error('Request timed out. Retry when connected.')); }, milliseconds);
  });
  try { return await Promise.race([work(controller.signal), deadline]); }
  finally { clearTimeout(timer!); }
}

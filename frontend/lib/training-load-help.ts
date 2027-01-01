export const TRAINING_LOAD_TERMS = [
  { term: 'CTL', plain: 'Fitness', name: 'Chronic Training Load', text: 'Your longer-term training-load baseline. In the Training Lab model it is an exponentially weighted average with a 42-day time constant: recent training counts more, and older training fades gradually. Think of it as accumulated load, not a direct fitness test.' },
  { term: 'ATL', plain: 'Fatigue', name: 'Acute Training Load', text: 'Your short-term training load. The modeled version uses the same weighting approach with a 7-day time constant, so it reacts faster to hard sessions and rest. It is a fatigue proxy, not a measurement of how tired you feel.' },
  { term: 'TSB', plain: 'Form', name: 'Training Stress Balance', text: 'CTL minus ATL for the same day. Negative means recent load is above your longer-term baseline; positive means recent load is below it. It is sometimes called form or freshness, but it does not prove readiness to race.' },
  { term: 'ACWR', plain: 'Load ratio', name: 'Acute:Chronic Workload Ratio', text: 'ATL divided by CTL. A value of 1 means they are equal; 1.2 means recent load is 20% above the longer-term baseline. The ratio is undefined when CTL is zero. App bands are guides, not a measured injury probability or a guaranteed safe range.' },
  { term: 'CTL, 28d', plain: 'Fitness change', name: 'Recent CTL change', text: 'The difference between the first and last CTL values in the latest window of up to 28 days. Positive means the baseline rose. The app needs at least 14 days to report this phase trend, so a shorter history may not cover a full 28 days.' },
] as const;
// Garmin does not share its own fitness and fatigue numbers on this connection,
// so every value is the app's estimate from each activity's training load.
export function trainingLoadSource(_source?: string | null, sample = false): string {
  if (sample) return 'Sample data: these values illustrate the app and are not your current training load.';
  return 'Training Lab works these out from the training load Garmin records for each activity. Garmin does not share its own fitness and fatigue numbers with this app. Days with no recorded activity count as zero load, so gaps in the synced history can make the numbers misleading.';
}

/** What today's form means for training, in plain words. Keyed by the API's form zone. */
export type FormTone = 'good' | 'steady' | 'watch';
const FORM_READS: Record<string, { title: string; text: string; tone: FormTone }> = {
  overreached: { title: 'Worn down. Ease off for a few days.', text: 'Fatigue is well ahead of fitness. Keep the next few days easy before another hard session.', tone: 'watch' },
  build: { title: 'Carrying fatigue. Normal in a build.', text: 'Recent training is above your usual level, which is how fitness gets built.', tone: 'steady' },
  peak: { title: 'Balanced. Good for quality work.', text: 'Fitness and fatigue are close to level, a good window for a hard session or a race.', tone: 'good' },
  detraining: { title: 'Fresh. A good day to go hard.', text: 'Fatigue is low, so a hard session or a race should feel good. Stay this fresh for weeks and fitness starts to slip.', tone: 'good' },
};
export function formRead(zone?: string | null): { title: string; text: string; tone: FormTone } {
  return (zone && FORM_READS[zone]) || { title: 'No form reading yet.', text: 'Form appears once a few weeks of training load are on file.', tone: 'steady' };
}

/** Swap Garmin abbreviations in server-written sentences for the plain words used on screen. */
const PLAIN_WORDS: [RegExp, string][] = [[/\bCTL\b/g, 'fitness'], [/\bATL\b/g, 'fatigue'], [/\bTSB\b/g, 'form'], [/\bACWR\b/g, 'load ratio']];
export function plainLoadWords(text?: string | null): string {
  if (!text) return '';
  const plain = PLAIN_WORDS.reduce((result, [pattern, word]) => result.replace(pattern, word), text);
  return plain.replace(/(^|[.!?]\s+)([a-z])/g, (_match, lead: string, letter: string) => lead + letter.toUpperCase());
}

/** The load ratio (ACWR) zone in plain words; falls back to the API's own label. */
const RATIO_READS: Record<string, string> = { under: 'Lighter than usual', optimal: 'Steady', elevated: 'Ramping up', danger: 'Ramping fast' };
export function ratioRead(zone?: string | null, label?: string | null): string {
  return (zone && RATIO_READS[zone]) || label || 'Recent load against usual';
}

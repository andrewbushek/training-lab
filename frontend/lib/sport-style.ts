import { sportLabel } from './format';

type Sport = { sport: string; typeKey?: string | null };
export function activitySport(activity: Sport): string {
  const key = activity.sport === 'other' && activity.typeKey ? activity.typeKey : activity.sport;
  // Garmin numbers its newer water sports: surfing_v2 is surfing.
  return ['strength', 'strength_training', 'weight_training'].includes(key) ? 'strength' : key.replace(/_v\d+$/, '');
}
export function sportColor(key: string): string {
  const family = ['strength', 'strength_training', 'weight_training'].includes(key) ? 'strength' : key;
  return `var(--sport-${['running','cycling','strength','walking','swimming'].includes(family) ? family : 'other'})`;
}
export function daySports(activities: Sport[]): string[] {
  return [...new Set(activities.map(activitySport))].sort();
}
export function sportBands(sports: string[]): string {
  if (!sports.length) return 'var(--calendar-empty)';
  if (sports.length === 1) return sportColor(sports[0]);
  return `linear-gradient(135deg, ${sports.map((s,i)=>`${sportColor(s)} ${i*100/sports.length}% ${(i+1)*100/sports.length}%`).join(', ')})`;
}
export function sportNames(sports: string[]): string { return sports.map(sportLabel).join(', '); }

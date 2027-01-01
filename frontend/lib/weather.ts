export type HeatLevel = "mild" | "warm" | "hot" | "very-hot" | "extreme";

export type DayWeather = {
  level: HeatLevel;
  start: string | null;
  end: string | null;
  temperatureC: number | null;
  feelsLikeC: number | null;
  dewPointC: number | null;
  rainPct: number | null;
  highC: number;
  highFeelsLikeC: number;
  hottestHour: string;
  slowdownPct: number | null;
  peakSlowdownPct: number | null;
  advice: string;
  basis: string;
};

export type WeatherResponse = {
  status: string;
  message?: string | null;
  locationLabel?: string | null;
  today: DayWeather | null;
  todayHeatPaceLabel: string | null;
  todayHeatWorkoutSteps?: string[] | null;
  summary?: { level: string; text: string } | null;
  days: { date: string; weekday: string; relation: string; weather?: DayWeather | null }[];
};

export const HEAT_LABEL: Record<string, string> = {
  mild: "Comfortable", warm: "Warm", hot: "Hot", "very-hot": "Very hot", extreme: "Dangerously hot",
};

/** Celsius first, Fahrenheit alongside, since both are in daily use here. */
export function degrees(celsius?: number | null): string {
  if (celsius == null || !Number.isFinite(celsius)) return "–";
  return `${Math.round(celsius)}°C (${Math.round(celsius * 9 / 5 + 32)}°F)`;
}

export function degreesShort(celsius?: number | null): string {
  return celsius == null || !Number.isFinite(celsius) ? "–" : `${Math.round(celsius)}°`;
}

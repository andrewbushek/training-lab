import raw from "@/data/catalog.json";
import type {
  ActivitySummary,
  Athlete,
  Meta,
  Note,
  PlanResponse,
  PrComparison,
  TodayResponse,
} from "./types";

type Catalog = {
  meta: Meta;
  today: TodayResponse;
  activities: { meta: Meta; activities: ActivitySummary[] };
  load: {
    meta: Meta;
    phase: TodayResponse["phase"];
    current: TodayResponse["load"];
    series: NonNullable<TodayResponse["load"]>[];
    weekly: { week: string; runMiles: number; rideMiles: number; load: number; sessions: number }[];
    flags: TodayResponse["flags"];
    bands: { tsbPeak: number[]; tsbBuild: number[]; acwrOptimal: number[]; acwrDanger: number };
  };
  fitness: {
    meta: Meta;
    goals: TodayResponse["goals"];
    vo2: { date: string; value: number }[];
    predictions: { date: string; marathon: number; half: number; tenK: number; fiveK: number }[];
    dynamics: {
      date: string;
      name: string;
      cadence: number | null;
      groundContactMs: number | null;
      strideLengthM: number | null;
      verticalOscCm: number | null;
      verticalRatio: number | null;
    } | null;
    prComparison: PrComparison;
    ctlSeries: { date: string; ctl: number }[];
    fitnessAge?: number | null;
    chronologicalAge?: number | null;
  };
  recovery: {
    meta: Meta;
    nights: {
      date: string;
      totalSleepSeconds: number | null;
      deepSleepSeconds: number | null;
      lightSleepSeconds: number | null;
      remSleepSeconds: number | null;
      awakeSeconds: number | null;
      overallScore: number | null;
      readiness: { level: "good" | "steady" | "low"; title: string; note: string; detail: string } | null;
      bodyBatteryPeak?: number | null;
      restingHeartRate: number | null;
      hrv: number | null;
      hrvWeeklyAvg?: number | null;
      hrvStatus?: string | null;
      avgStress: number | null;
      bodyBatteryEnd?: number | null;
      bodyBatteryCharged?: number | null;
      bodyBatteryDrained?: number | null;
      spo2Avg?: number | null;
      spo2Low?: number | null;
      hydrationMl?: number | null;
      hydrationGoalMl?: number | null;
      fitnessAge?: number | null;
      load: number | null;
      tsb: number | null;
    }[];
    flags: TodayResponse["flags"];
    baselines: {
      restingHeartRate: number | null;
      hrv: number | null;
      sleepScore: number | null;
      bodyBatteryPeak?: number | null;
      bodyBatteryEnd?: number | null;
      spo2Avg?: number | null;
      hydrationMl?: number | null;
    };
    story: string;
  };
  plan: PlanResponse;
  settings: {
    meta: Meta;
    athlete: Athlete;
    defaults: Athlete;
    lockedName: string;
    thresholds: { training: Record<string, number>; outlier: Record<string, number> };
    /** Races whose course the app already has. */
    knownCourses?: string[];
    sync: Meta;
  };
  notes: { meta: Meta; notes: Note[] };
};

export const catalog = raw as unknown as Catalog;

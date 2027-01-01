export type Meta = {
  clientSnapshot?: { savedAt: number; refreshing: boolean; failed?: boolean };
  mode: "demo" | "live";
  sample: boolean;
  asOf: string;
  athleteName: string;
  secretConfigured: boolean;
  secretSource: string;
  authRequired: boolean;
  lastSyncAt?: string | null;
  tokenExpiresAt?: string | null;
  lastSync?: {
    partial?: boolean;
    retryAfterAt?: string | null;
    warnings?: string[];
    progress?: { coreComplete?: boolean; weatherRemaining?: number | null };
    activities?: number;
    sleepNights?: number;
    wellnessDays?: number;
    endpoints?: { name: string; ok: boolean; status?: number }[];
    window?: { start: string; end: string };
  } | null;
};

export type Session = {
  sport: string;
  title: string;
  purpose: string;
  distanceMeters: number;
  paceLabel: string | null;
  heatPaceLabel?: string | null;
  status: string;
  durationMinutes?: number;
  /** Strength: how hard to lift, in words. A done run: what it was (easy, long or hard). */
  effort?: string | null;
  /** A done session: the recorded activity it came from. */
  activityId?: string;
  warmup?: string;
  restSeconds?: number;
  safetyNote?: string;
  exercises?: StrengthExercise[];
  workoutSteps?: string[];
  heatWorkoutSteps?: string[];
  workoutNote?: string;
  workoutRebalanceNote?: string;
  workoutSegments?: { kind: string; count: number; distanceMeters: number; paceSecondsPerMile: number; targetType?: "time" | "distance"; durationSeconds?: number }[];
  /** Strength only: lower / single / light, where it sits, and the warm-up as steps. */
  template?: "lower" | "single" | "light";
  placement?: "open" | "after-easy-run" | "after-hard-run";
  warmupSteps?: string[];
  equipment?: StrengthEquipment;
};

export type StrengthEquipment = "bodyweight" | "dumbbells" | "gym";
export type StrengthExercise = { name: string; sets: number; reps: string; cue: string; effort?: string; restSeconds?: number; why?: string };
export type StrengthPlan = {
  requested: number; scheduled: number; logged?: number; equipment: string; notes: string[];
  phase?: "off" | "paused" | "build" | "easier" | "taper" | "race-week" | "post-race" | "light";
  blockWeek?: number; phaseLabel?: string;
  days?: { date: string; weekday: string; title: string; placement: string; durationMinutes: number }[];
};

export type LoadPoint = {
  date: string;
  load: number;
  ctl: number;
  atl: number;
  tsb: number;
  acwr: number | null;
  tsbZone: string;
  acwrZone: string;
  tsbLabel: string;
  acwrLabel: string;
  source: string;
};

export type SleepCard = {
  date: string;
  totalSleepSeconds: number | null;
  deepSleepSeconds: number | null;
  lightSleepSeconds: number | null;
  remSleepSeconds: number | null;
  awakeSeconds: number | null;
  overallScore: number | null;
  /** Never sent: Garmin's sleep feed here has no recovery or quality score. Kept optional so older screens still compile. */
  recoveryScore?: number | null;
  avgRespiration?: number | null;
};

export type Marker = { key: string; label: string; seconds: number };

export type Goals = {
  goalSeconds: number | null;
  goalLabel: string;
  goalPaceMi: string;
  goalPaceKm: string;
  prSeconds: number | null;
  prLabel: string | null;
  prRaceName: string;
  prDate: string;
  prBuildStart: string;
  prBuildEnd: string;
  bqSeconds: number | null;
  bqLabel: string;
  bqAgeGroup: string;
  bq35Label: string;
  cutoffSeconds: number | null;
  cutoffLabel: string;
  cutoffBufferMin: number | null;
  triathlonGoal: string;
  predictedSeconds: number | null;
  predictedLabel: string | null;
  predictedAsOf: string | null;
  halfLabel: string | null;
  tenKLabel: string | null;
  fiveKLabel: string | null;
  gapToGoalSeconds: number | null;
  gapToCutoffSeconds: number | null;
  gapToBqSeconds: number | null;
  gapToPrSeconds: number | null;
  markers: Marker[];
  age: number | null;
};

export type Flag = {
  id: string;
  date: string;
  metric: string;
  title: string;
  detail: string;
  value: number;
  z: number;
  activityId: string | null;
};

/** What a run was: Coach's read of it, or the runner's own call. */
export type RunVerdict = {
  kind: "easy" | "recovery" | "long" | "workout" | "race" | "unknown";
  hard: boolean | null;
  summary: string;
  reason: string;
  source: "coach" | "you" | "evidence";
  at: string;
};
export type RunEffort = "easy" | "long" | "hard" | "unknown";

/** A freely licensed photo of an area, with what its license asks to be shown. */
export type AreaPhoto = {
  id: string;
  /** The place, as the card names it. */
  subject: string;
  /** Which part to keep when cropped, as a CSS object-position. */
  focus?: string | null;
} & (
  | { /** Taken by the athlete, so there is nobody else to credit. */ own: true }
  | { own?: false; /** What its author called it. */ title: string; author: string; license: string; licenseUrl: string; source: string }
);
/** The area a run or race belongs to. */
export type Scene = { id: string; place: string; photo: AreaPhoto | null };

export type ActivitySummary = {
  typeKey?: string;
  verdict?: RunVerdict | null;
  effort?: RunEffort | null;
  id: string;
  sport: string;
  date: string;
  name: string;
  distanceMeters: number;
  durationSeconds: number;
  pacePerKmSeconds: number | null;
  adjPacePerKmSeconds: number | null;
  avgHr: number | null;
  maxHr?: number | null;
  avgPower: number | null;
  normPower: number | null;
  trainingLoad: number | null;
  trainingEffectLabel: string;
  elevationGain: number | null;
  tempC: number | null;
  dewPointC: number | null;
  conditions: string | null;
  highlight: string;
  splitPaces: number[];
  tsb: number | null;
  route?: number[][] | null;
  /** Where the route's first point is, for the streets behind it. Never written to device storage. */
  startLat?: number | null;
  startLon?: number | null;
  /** Where it spent the most time, when that is an area the app knows. The full log leaves it out. */
  scene?: Scene | null;
  paceDeltaSecondsPerMile?: number;
};

export type Split = {
  km: number;
  distanceMeters: number;
  durationSeconds: number;
  pacePerKmSeconds: number | null;
  hr: number | null;
  elevationGain?: number | null;
};

/** Where an activity's splits came from: Garmin, its full samples at sync, or an estimate from the stored trace. */
export type SplitsSource = "samples" | "series";

export type Rep = {
  kind: string;
  label: string;
  distanceMeters: number;
  pacePerKmSeconds: number;
  hr: number | null;
};

export type ActivityDetail = ActivitySummary & {
  splits: Split[];
  splitsSource?: SplitsSource;
  reps: Rep[];
  series: { t: number; hr: number | null; pace: number | null }[];
  polyline: number[][];
  cadence?: number | null;
  groundContactMs?: number | null;
  strideLengthM?: number | null;
  verticalOscCm?: number | null;
  verticalRatio?: number | null;
  aerobicTe?: number | null;
  anaerobicTe?: number | null;
  calories?: number | null;
  windKph?: number | null;
  humidityPct?: number | null;
  weatherSentence: string;
  /** Why a session outdoors has no map: its route is still to come, or Garmin has none. */
  routeState?: "waiting" | "none" | null;
  zones: { estimated: boolean; note: string; shares: { zone: string; share: number }[] } | null;
  context: {
    sleepScore: number | null;
    bodyBattery: number | null;
    sleepHours: number | null;
    restingHeartRate: number | null;
    hrv: number | null;
    load: LoadPoint | null;
  };
  similar: ActivitySummary[];
  flags: Flag[];
};

// How the VO2 max shown was produced. Garmin does not share its number on this
// connection, so the app estimates one from pace and heart rate.
export type Vo2Info = {
  vo2Source?: "garmin" | "estimate" | null;
  vo2Basis?: { maxHeartRate: number | null; maxHeartRateSource: string; restingHeartRate: number | null; restingHeartRateSource: string; windowDays: number; runsUsed: number; missing: string | null } | null;
  watchVo2max?: number | null;
  predictionSource?: "garmin" | "estimate" | null;
};
export type WeekGlance = {
  weekStart: string;
  targetMiles: number | null;
  loggedMiles: number | null;
  plannedRunMiles: number | null;
  weekFeel?: string | null;
  days: { date: string; weekday: string; relation: string; sessions: { sport: string; title: string; status: string; distanceMeters: number; durationMinutes?: number | null; paceLabel?: string | null; effort?: string | null; activityId?: string }[] }[];
};
/** Coach's short note for the morning. Only sent when it was written for today. */
export type MorningBrief = {
  date: string;
  headline: string;
  body: string;
  call: "go" | "ease" | "rest";
  createdAt: string;
  sleepIncluded: boolean;
};
export type TodayResponse = {
  /** Missing from older servers; null when Coach has not written one today. */
  brief?: MorningBrief | null;
  week?: WeekGlance;
  /** Missing from older servers. */
  raceBoard?: RaceBoard;
  /** Where the athlete trains, with the day's photo of it. Never written to device storage. */
  trainingScene?: Scene | null;
  vo2max?: { value: number; date: string; change28: number | null; source?: "garmin" | "estimate" } | null;
  runningMileage?: { last7: { miles: number; runs: number; missingDistance: number; start: string }; week: { miles: number; runs: number; missingDistance: number; start: string }; end: string; timezone: string; dateFallbackRuns: number };
  meta: Meta;
  date: string;
  weekday: string;
  headline: string;
  dek: string;
  session: Session | null;
  phase: { name: string; description: string; ctlTrend: number; ctlDelta28: number | null };
  sleep: SleepCard | null;
  wellness: {
    date?: string;
    restingHeartRate?: number | null;
    minHeartRate?: number | null;
    maxHeartRate?: number | null;
    hrv?: number | null;
    hrvWeeklyAvg?: number | null;
    hrvStatus?: string | null;
    avgStress?: number | null;
    steps?: number | null;
    bodyBatteryCharged?: number | null;
    bodyBatteryDrained?: number | null;
    bodyBatteryLatest?: number | null;
    bodyBatteryHigh?: number | null;
    bodyBatteryEnd?: number | null;
    spo2Avg?: number | null;
    spo2Low?: number | null;
    hydrationMl?: number | null;
    hydrationGoalMl?: number | null;
    fitnessAge?: number | null;
    chronologicalAge?: number | null;
  } | null;
  load: LoadPoint | null;
  goals: Goals;
  flags: Flag[];
  recent: ActivitySummary[];
  nights: { date: string; score: number | null; recovery: number | null; hours: number | null }[];
  formSeries: { date: string; tsb: number; ctl: number; atl: number }[];
};

export type PlanDay = {
  date: string;
  weekday: string;
  relation: string;
  sessions: Session[];
  weather?: import("./weather").DayWeather | null;
};

export type PrComparison = {
  label: string;
  reconstructed: boolean;
  start: string;
  end: string;
  raceName: string;
  avgWeeklyMiles: number | null;
  peakWeeklyMiles: number | null;
  peakCtl: number | null;
  recentAvgMiles: number | null;
  typicalWeeklyMiles: number | null;
  currentCtl: number | null;
  weeks: { week: string; miles: number | null; ctl: number | null }[];
};

export type SeasonPhase = "base" | "build" | "peak" | "taper" | "race";

/** One week on the road to race day. Miles and long run are targets, not records. */
export type SeasonWeek = {
  weekStart: string;
  phase: SeasonPhase;
  miles: number;
  longRunMiles: number;
  downWeek: boolean;
  workout: string;
  focus: string;
};

/** The season plan Coach wrote, as the Plan screen shows it. */
export type SeasonView = {
  available: boolean;
  canBuild: boolean;
  coachEnabled: boolean;
  /** A season exists but the race or goal changed since it was written. */
  stale: boolean;
  raceName?: string | null;
  raceDate?: string | null;
  createdAt?: string;
  summary?: string;
  goalRead?: string;
  weeks?: SeasonWeek[];
  limitNotes?: string[];
  currentWeekStart?: string;
  weekNumber?: number | null;
  totalWeeks?: number;
  peakMiles?: number;
  peakLongRunMiles?: number;
  /** The race's course was added or changed after these weeks were written. */
  courseIsNew?: boolean;
};

export type PlanPreferences = {
  datedRunMiles?: Record<string, number>;
  mileageMiles: number | null;
  /** The Monday an asked-for weekly total belongs to. Set by the server. */
  mileageWeek?: string | null;
  weekFeel: "normal" | "recovery" | "hard" | "sharpening";
  availableDays: string[];
  doubleDays: string[];
  note: string;
  runDayMiles?: Record<string, number>;
  fullRestDays?: string[];
  /** 0 to 3. Two is the recommended regimen; the third is a short light session. */
  strengthSessions?: number;
  strengthEquipment?: StrengthEquipment;
  /** Preferred lifting days; empty lets the planner choose. Never a full-rest day. */
  strengthDays?: string[];
  runWorkouts?: "balanced" | "easy";
  /** Easy rides in minutes: every week by weekday, or one-off by ISO date. */
  rideDays?: Record<string, number>;
  datedRides?: Record<string, number>;
};

export type PlanResponse = {
  requestedMiles?: number | null;
  requestConflict?: boolean;
  basis?: { asOf: string; method: string; recoveryDays: number; recoveryLowDays: number; loadAvailable: boolean; recentWeeklyMiles: number | null; weekOffset: number; message: string };
  strengthPlan?: StrengthPlan;
  weatherSummary?: { level: string; text: string } | null;
  preferences?: PlanPreferences;
  scheduleNote?: string | null;
  unscheduledMiles?: number;
  meta: Meta;
  weekStart: string;
  weekFeel: string;
  forcedNote: string | null;
  targetMiles: number;
  loggedMiles: number;
  plannedRunMiles: number;
  recentWeeklyMiles: number | null;
  anchors: { easy: string; threshold: string; thresholdSource: string; goal: string };
  headline: string;
  dek: string;
  assessment: string;
  watch: string;
  goalLine: string;
  days: PlanDay[];
  prComparison: PrComparison;
  today: PlanDay;
  primaryRace?: RaceGoal | null;
  season?: SeasonView;
  seasonWeek?: SeasonWeek | null;
  forecast?: { status: string; provider?: string; locationLabel?: string; timezone?: string; availabilityBasis?: string; earliestStart?: string; window?: string; rankingBasis?: string; message: string; days?: { date: string; message: string; suggestedWindows: { startLocal: string; endLocal: string; rationale: string }[] }[] };
  weatherPaceGuidance?: { adjustedGoalPaceMi: string; slowdownPct: number; explanation: string } | null;
  scorecard?: { overall: number; training: number; recovery: number | null; goalProgress: number | null; method: string; claudeEnabled: boolean; message: string };
};

/** Coach's Sunday look back at the week, with an optional plan for the week ahead. */
export type WeekReview = {
  id: string;
  /** The Monday of the week that was reviewed. */
  weekStart: string;
  grade: "ahead" | "on-track" | "behind";
  summary: string;
  next: string;
  createdAt: string;
  accepted: boolean;
  acceptedAt: string | null;
  weekOffset: 0 | 1 | null;
  /** Null when Coach suggested no change, or the proposed week has passed. */
  proposal: PlanResponse | null;
};
export type ReviewResponse = { review: WeekReview | null };
export type PushStatus = { available: boolean; publicKey: string | null; devices: number };

export type Note = {
  id: string;
  date: string;
  title: string;
  body: string;
  kind: string;
  starred: boolean;
  sample: boolean;
  createdAt: string;
  deleted?: boolean;
  mediaIds?: string[];
  data?: Record<string, string | number | boolean | null | string[]>;
};

/** Evenly spaced heights over a distance, start to finish. Read from a course file on this device; never positions. */
export type SavedCourse = { distanceKm: number; heightsM: number[] };
export type RaceClimb = { fromKm: number; km: number; climbM: number; gradePct: number };
/** What the server reads from a course. */
export type CourseView = {
  heightsM: number[];
  climbM: number; descentM: number; lowM: number; highM: number; highKm: number;
  kind: "flat" | "rolling" | "hilly";
  climbs: RaceClimb[];
  source: { own: boolean; label?: string; url?: string; year?: number; loops?: number };
};
export type RaceLeg = { sport: "swimming" | "cycling" | "running"; distanceKm: number; goalSeconds?: number | null; course?: SavedCourse | null };
export type RaceGoal = { id: string; name: string; date: string; sport?: "running" | "triathlon"; distanceKm: number; goalSeconds: number | null; legs?: RaceLeg[]; course?: SavedCourse | null };
export type RaceRowLeg = Omit<RaceLeg, "course"> & { course?: CourseView | null };
export type RaceRow = Omit<RaceGoal, "course" | "legs"> & { scene?: Scene | null; course?: CourseView | null; legs?: RaceRowLeg[] };
export type RaceBoard = { races: RaceRow[]; primaryRaceId: string | null; trainingScene?: Scene | null; trainingClimbPerKm?: number | null };
export type ForecastLocation = { label: string; latitude: number; longitude: number };

export type Athlete = {
  name: string;
  currentAge: number | null;
  goalMarathonSeconds: number | null;
  watchVo2max?: number | null;
  bqTargets: Record<string, number>;
  bqCutoffBufferSeconds: number | null;
  triathlonGoal: string;
  prMarathonSeconds: number | null;
  prDate: string;
  prRaceName: string;
  prBuildStart: string;
  prBuildEnd: string;
  timezone: string;
  races: RaceGoal[];
  primaryRaceId: string | null;
  forecastLocation: ForecastLocation | null;
  forecastLocationMode?: "explicit" | "recent-activity" | "disabled";
  forecastWindow?: "morning" | "all-day";
  forecastEarliestStart?: string | null;
};

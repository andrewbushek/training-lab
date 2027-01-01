import type { TodayResponse } from '@/lib/types';
import { shortDate } from '@/lib/format';

export function RunningMileage({ mileage }: { mileage: NonNullable<TodayResponse['runningMileage']> }) {
  return <section className="mileage-panel" aria-label="Running mileage">
    <div className="mileage-grid">
      {([['last7','Last 7 days'],['week','This week']] as const).map(([key,label])=>{
        const row=mileage[key];
        return <article className="mileage-metric" key={key}>
          <h3>{label}</h3>
          <p className="metric-value"><span className="num">{row.miles.toFixed(1)}</span> <span>mi</span></p>
          <p className="metric-detail">{row.runs} {row.runs === 1 ? 'run' : 'runs'}, {shortDate(row.start)} to {shortDate(mileage.end)}</p>
          {row.missingDistance ? <p className="metric-detail">{row.missingDistance} missing distance</p> : null}
        </article>;
      })}
    </div>
    <details className="chart-more"><summary>How miles are counted</summary><p>Running only, and the week starts on Monday. Dates use {mileage.timezone}. Sync Garmin for recent activities.{mileage.dateFallbackRuns ? ' Some runs use Garmin’s recorded date because their absolute start time is unavailable.' : ''} Missing distances are excluded.</p></details>
  </section>;
}

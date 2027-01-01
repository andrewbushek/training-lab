"use client";

import Link from "next/link";
import { LoadCharts } from "@/components/Charts";
import { TrainingLoadGuide } from "@/components/TrainingLoadGuide";
import { Shell } from "@/components/Shell";
import { useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { shortDate, signed } from "@/lib/format";
import { formRead, plainLoadWords, ratioRead } from "@/lib/training-load-help";

// The gauge shows form from deep fatigue on the left to full rest on the right.
const GAUGE_MIN = -50, GAUGE_MAX = 30;
function gaugeShare(value: number): number {
  return ((Math.min(GAUGE_MAX, Math.max(GAUGE_MIN, value)) - GAUGE_MIN) / (GAUGE_MAX - GAUGE_MIN)) * 100;
}

function FormGauge({ tsb, zone, build, peak }: { tsb: number; zone: string; build: number[]; peak: number[] }) {
  const edges = [GAUGE_MIN, build[0], peak[0], peak[1], GAUGE_MAX];
  const zones = [
    { id: "overreached", label: "Worn down" },
    { id: "build", label: "Building" },
    { id: "peak", label: "Balanced" },
    { id: "detraining", label: "Fresh" },
  ];
  return <div className="form-gauge" role="img" aria-label={`Form ${signed(tsb)} sits in the ${zones.find(item => item.id === zone)?.label.toLowerCase() || "unlabelled"} range. Ranges run from worn down below ${signed(build[0])}, through building and balanced, to fresh above ${signed(peak[1])}.`}>
    <div className="form-gauge-track">
      {zones.map((item, index) => <i key={item.id} className={item.id === zone ? "is-here" : undefined} style={{ width: `${gaugeShare(edges[index + 1]) - gaugeShare(edges[index])}%` }} />)}
      <b style={{ left: `${gaugeShare(tsb)}%` }} />
    </div>
    <div className="form-gauge-names" aria-hidden="true">
      {zones.map((item, index) => <span key={item.id} className={item.id === zone ? "is-here" : undefined} style={{ width: `${gaugeShare(edges[index + 1]) - gaugeShare(edges[index])}%` }}>{item.label}</span>)}
    </div>
  </div>;
}

export default function LoadPage() {
  const { data, source } = useLab("/load?days=126", catalog.load);
  const current = data.current;
  const read = formRead(current?.tsbZone);
  const build = data.bands?.tsbBuild?.length === 2 ? data.bands.tsbBuild : [-30, -10];
  const peak = data.bands?.tsbPeak?.length === 2 ? data.bands.tsbPeak : [-10, 5];
  return (
    <Shell meta={data.meta} source={source}>
      <div className="insight">
        <header className="insight-top"><h1>Training load</h1><p>{data.phase.name}</p></header>

        <div className="insight-lead">
        <article className="hero" data-tone={read.tone}>
          <p className="hero-label"><i className="effort-dot" aria-hidden="true" />Form today</p>
          <h2>{read.title}</h2>
          <div className="balance" role="group" aria-label={current ? `Fitness ${Math.round(current.ctl)} minus fatigue ${Math.round(current.atl)} gives form ${signed(current.tsb)}` : "No load values yet"}>
            <div className="balance-term"><span className="balance-name">Fitness</span><strong className="num">{current ? Math.round(current.ctl) : "–"}</strong><span className="balance-hint">CTL</span></div>
            <span className="balance-op" aria-hidden="true">−</span>
            <div className="balance-term"><span className="balance-name">Fatigue</span><strong className="num">{current ? Math.round(current.atl) : "–"}</strong><span className="balance-hint">ATL</span></div>
            <span className="balance-op" aria-hidden="true">=</span>
            <div className="balance-term is-result"><span className="balance-name">Form</span><strong className="num">{current ? signed(current.tsb) : "–"}</strong><span className="balance-hint">TSB</span></div>
          </div>
          {current ? <FormGauge tsb={current.tsb} zone={current.tsbZone} build={build} peak={peak} /> : null}
          <p className="hero-purpose">{read.text}</p>
          <p className="hero-caveat">Training Lab estimates these from each activity's training load. Form only knows your training, not how you slept or how your legs feel.</p>
        </article>

        <section className="tiles" aria-label="Load ratio and fitness change">
          <div className="tile">
            <span className="tile-label">Load ratio</span>
            <strong className="num">{current?.acwr?.toFixed(2) ?? "–"}</strong>
            <span className="tile-note">{ratioRead(current?.acwrZone, current?.acwrLabel)}</span>
            <span className="tile-sub">Recent load against usual (ACWR)</span>
          </div>
          <div className="tile">
            <span className="tile-label">Fitness change</span>
            <strong className="num">{data.phase.ctlDelta28 == null ? "–" : signed(data.phase.ctlDelta28)}</strong>
            <span className="tile-note">Over the last 28 days</span>
            <span className="tile-sub">Change in fitness (CTL)</span>
          </div>
        </section>
        </div>

        {data.phase.description ? <p className="insight-note">{plainLoadWords(data.phase.description)}</p> : null}

        <section aria-label="Load over time">
          <div className="section-head"><h2>How it has moved</h2></div>
          {data.series?.length ? <LoadCharts series={data.series} weekly={data.weekly} bands={data.bands} /> : <p className="empty">No training load on file yet.</p>}
        </section>

        <section aria-label="Things to watch">
          <div className="section-head"><h2>Worth a look</h2></div>
          {data.flags?.length ? data.flags.map((flag) => (
            <div className="flag" key={flag.id}>
              <strong>{plainLoadWords(flag.title)}</strong>
              <p>
                {shortDate(flag.date)}. {plainLoadWords(flag.detail)}{" "}
                {flag.activityId ? <Link href={`/activity/?id=${encodeURIComponent(flag.activityId)}`}>Open the activity</Link> : null}
              </p>
            </div>
          )) : <p className="quiet">Nothing flagged in this window.</p>}
        </section>

        <TrainingLoadGuide source={current?.source} sample={data.meta.sample} />
      </div>
    </Shell>
  );
}

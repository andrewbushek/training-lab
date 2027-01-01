import { TRAINING_LOAD_TERMS, trainingLoadSource } from '@/lib/training-load-help';
import './training-load-guide.css';

export function TrainingLoadGuide({ source, sample = false }: { source?: string | null; sample?: boolean }) {
  return <details className="training-load-guide">
    <summary>What fitness, fatigue and form mean</summary>
    <dl>{TRAINING_LOAD_TERMS.map(item => <div key={item.term}><dt><span className="load-guide-plain">{item.plain}</span> <span className="load-guide-term">{item.term} · {item.name}</span></dt><dd>{item.text}</dd></div>)}</dl>
    <p className="load-guide-source">{trainingLoadSource(source, sample)}</p>
    <p className="quiet">Use these trends alongside sleep, soreness, recent illness and how the session feels. Load points are not calories. The estimate starts from the first day on file, so a short history is less reliable.</p>
  </details>;
}

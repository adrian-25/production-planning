/*
 * Kind: component
 * Purpose: the run's lever tiles (fill rate, shortfall, three loss causes, overtime, additional manpower, SKUs at zero days) in plain
 *          language. Loss tiles carry their bucket colour as a bar on the tile edge; the text always names the cause.
 * Used by: RunKpis.
 */
import type { RunSummary } from '../api/types';
import { leverTiles } from '../lib/kpis';

export function KpiStrip({ summary }: { summary: RunSummary }) {
  return (
    <ul className="kpi-row" aria-label="Key figures">
      {leverTiles(summary).map((t) => (
        <li key={t.id} className={`kpi${t.bucket ? ` kpi--${t.bucket}` : ''}`} data-testid={`kpi-${t.id}`}>
          <span className="kpi__label">{t.label}</span>
          <span className="kpi__value">{t.value}</span>
          <span className="kpi__unit">{t.unit}</span>
          {t.note ? <span className="kpi__note">{t.note}</span> : null}
        </li>
      ))}
    </ul>
  );
}

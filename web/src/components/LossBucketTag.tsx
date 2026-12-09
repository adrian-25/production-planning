/*
 * Kind: component
 * Purpose: a loss bucket's name with its Dashboard colour (orange = RM/PM, purple = capacity, rose = data gap or not planned). The text
 *          is always shown, so colour is never the only signal; LossLegend names the three colours.
 * Used by: SheetTableView (Loss_Explainer), RunKpis, CompareTables.
 */
import type { ReactNode } from 'react';
import { LOSS_BUCKET_NAME, type LossBucket } from '../lib/labels';

export function LossBucketTag({ bucket, children }: { bucket: LossBucket; children: ReactNode }) {
  return (
    <span className={`bucket bucket--${bucket}`} data-bucket={bucket}>
      {children}
    </span>
  );
}

export function LossLegend() {
  return (
    <p className="bucket-legend" data-testid="loss-legend">
      <strong>Colour key:</strong>{' '}
      {(Object.keys(LOSS_BUCKET_NAME) as LossBucket[]).map((b) => (
        <LossBucketTag key={b} bucket={b}>
          {LOSS_BUCKET_NAME[b]}
        </LossBucketTag>
      ))}
    </p>
  );
}

/*
 * Kind: component
 * Purpose: marks a run as a full run or as a preview, using the exact preview wording the planners agreed.
 * Used by: RunsScreen, RunDetailScreen, CompareScreen.
 */
import { PREVIEW_LABEL } from '../lib/labels';
import { XBadge } from '../ui';

export function RunKindBadge({ kind }: { kind: string }) {
  return kind === 'preview' ? <XBadge tone="warning">{PREVIEW_LABEL}</XBadge> : <XBadge>Full run (workbook)</XBadge>;
}

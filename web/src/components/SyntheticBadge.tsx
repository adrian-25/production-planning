/*
 * Kind: component
 * Purpose: the visible "SYNTHETIC test data" marker for inputs whose name starts with SYNTHETIC (or that the check says are synthetic).
 * Used by: InputsScreen, StartRunForm, AssistantSidebar.
 */
import { SYNTHETIC_LABEL } from '../lib/labels';
import { XBadge } from '../ui';

export function SyntheticBadge() {
  return <XBadge tone="warning">{SYNTHETIC_LABEL}</XBadge>;
}

/*
 * Kind: component
 * Purpose: the "Back" and "Next" links at the bottom of a step screen, so the user is always told what to do next.
 * Used by: the four step screens.
 */
import { Link } from 'react-router-dom';
import { FLOW_STEPS } from '../lib/flow';

export function FlowNext({ current, nextTo, disabledReason }: { current: 1 | 2 | 3 | 4; nextTo?: string; disabledReason?: string }) {
  const prev = FLOW_STEPS[current - 2];
  const next = FLOW_STEPS[current];
  return (
    <div className="flow-next" data-testid="flow-next">
      {prev ? (
        <Link to={prev.to} className="x-button x-button--secondary">
          Back: {prev.label}
        </Link>
      ) : (
        <span />
      )}
      {next ? (
        <span className="flow-next__right">
          {disabledReason ? <span className="flow-next__hint">{disabledReason}</span> : null}
          <Link to={nextTo ?? next.to} className="x-button x-button--primary" data-testid="flow-next-link">
            Next: {next.label}
          </Link>
        </span>
      ) : null}
    </div>
  );
}

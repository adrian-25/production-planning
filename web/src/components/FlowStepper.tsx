/*
 * Kind: component
 * Purpose: the "1 Upload and check, 2 Run, 3 Plan, 4 What-if" bar at the top of each step screen. The current step is marked with
 *          aria-current="step"; earlier steps are shown as done. Every step is a link, so the user can go back or jump ahead.
 * Used by: the four step screens.
 */
import { Link } from 'react-router-dom';
import { FLOW_STEPS } from '../lib/flow';

export function FlowStepper({ current }: { current: 1 | 2 | 3 | 4 }) {
  return (
    <nav className="stepper" aria-label="Guided steps" data-testid="flow-stepper">
      <ol className="stepper__list">
        {FLOW_STEPS.map((s) => {
          const state = s.n < current ? 'done' : s.n === current ? 'current' : 'todo';
          return (
            <li key={s.n} className={`stepper__item stepper__item--${state}`}>
              <Link to={s.to} className="stepper__link" aria-current={s.n === current ? 'step' : undefined}>
                <span className="stepper__num" aria-hidden="true">
                  {s.n}
                </span>
                <span className="stepper__label">
                  <span className="visually-hidden">Step {s.n}{state === 'done' ? ' (done)' : ''}: </span>
                  {s.label}
                </span>
              </Link>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

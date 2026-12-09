/*
 * Kind: component
 * Purpose: the left navigation. The company logo (white on the black bar), the four guided steps, and a quiet "History" menu that holds
 *          Runs, Compare, Changes, Approvals and Audit (Audit only for roles that may read it). A count badge shows requests waiting for an
 *          approver, on Approvals and on the closed History menu. Below: who is signed in, and Sign out.
 * Used by: AppShell.
 */
import { NavLink, useLocation } from 'react-router-dom';
import { useAppData } from '../hooks/useAppData';
import { useAuth } from '../hooks/useAuth';
import { FLOW_STEPS, HISTORY_LINKS } from '../lib/flow';
import { roleLabel } from '../lib/labels';
import { XBadge, XButton } from '../ui';

export function NavBar() {
  const { user, can, logout } = useAuth();
  const { approvals } = useAppData();
  const { pathname } = useLocation();
  const count = approvals.length;
  const inHistory = HISTORY_LINKS.some((l) => pathname === l.to || pathname.startsWith(`${l.to}/`));

  return (
    <nav className="nav" aria-label="Main">
      <img className="nav__logo" src="/gcpl-logo-white.png" alt="Godrej Consumer Products" width={990} height={125} />
      <p className="nav__brand">Production Planning</p>
      <ol className="nav__list nav__steps">
        {FLOW_STEPS.map((s) => (
          <li key={s.n}>
            <NavLink to={s.to} className={({ isActive }) => `nav__link${isActive ? ' nav__link--active' : ''}`}>
              <span className="nav__num" aria-hidden="true">
                {s.n}
              </span>
              <span className="nav__label">{s.label}</span>
            </NavLink>
          </li>
        ))}
      </ol>
      <details className="nav__history" open={inHistory || undefined}>
        <summary className="nav__history-summary">
          History
          {count > 0 ? (
            <span data-testid="history-count">
              <XBadge tone="warning">
                {count}
                <span className="visually-hidden"> waiting</span>
              </XBadge>
            </span>
          ) : null}
        </summary>
        <ul className="nav__list">
          {HISTORY_LINKS.filter((l) => l.to !== '/audit' || can('read_audit')).map((l) => (
            <li key={l.to}>
              <NavLink to={l.to} className={({ isActive }) => `nav__link nav__link--quiet${isActive ? ' nav__link--active' : ''}`}>
                {l.label}
                {l.to === '/approvals' && count > 0 ? (
                  <span data-testid="approvals-count">
                    <XBadge tone="warning">
                      {count}
                      <span className="visually-hidden"> waiting</span>
                    </XBadge>
                  </span>
                ) : null}
              </NavLink>
            </li>
          ))}
        </ul>
      </details>
      <div className="nav__user">
        <p className="nav__name">{user?.display_name}</p>
        <p className="nav__role">
          <XBadge>{roleLabel(user?.role)}</XBadge>
        </p>
        <XButton variant="secondary" onClick={() => void logout()} data-testid="sign-out">
          Sign out
        </XButton>
      </div>
    </nav>
  );
}

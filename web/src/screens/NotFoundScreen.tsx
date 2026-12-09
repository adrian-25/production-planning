/*
 * Kind: screen
 * Purpose: shown for an address that does not exist, with a way back.
 * Used by: AppRoutes (catch-all route).
 */
import { Link } from 'react-router-dom';
import { XPageTitle } from '../ui';

export function NotFoundScreen() {
  return (
    <>
      <XPageTitle title="Page not found" />
      <p>
        There is nothing at this address. Go to <Link to="/inputs">Inputs</Link>.
      </p>
    </>
  );
}

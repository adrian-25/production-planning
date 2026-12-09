/*
 * Kind: hook
 * Purpose: the current time in milliseconds, refreshed every second while `active` is true, so an elapsed-time label keeps counting.
 * Used by: JobProgress, RunStatusBar.
 */
import { useEffect, useState } from 'react';

export function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return undefined;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [active]);
  return now;
}

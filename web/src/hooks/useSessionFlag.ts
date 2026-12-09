/*
 * Kind: hook
 * Purpose: a boolean remembered in sessionStorage (cleared when the tab closes). Used only for harmless layout choices,
 *          never for anything about who the user is.
 * Used by: AssistantSidebar (open or closed).
 */
import { useCallback, useState } from 'react';

export function useSessionFlag(key: string, initial: boolean): [boolean, (value: boolean) => void] {
  const [value, setValue] = useState<boolean>(() => {
    try {
      const stored = window.sessionStorage.getItem(key);
      return stored === null ? initial : stored === '1';
    } catch {
      return initial;
    }
  });
  const set = useCallback(
    (next: boolean) => {
      setValue(next);
      try {
        window.sessionStorage.setItem(key, next ? '1' : '0');
      } catch {
        // storage unavailable (private mode): the choice just is not remembered
      }
    },
    [key],
  );
  return [value, set];
}

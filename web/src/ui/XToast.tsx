/*
 * Kind: UI adapter component + hook (mimics shared-ui XToast / useToast)
 * Purpose: short messages in a live region. Errors use role=alert and stay until dismissed; others disappear after a few seconds.
 * Used by: the app root (provider) and every screen (useToast).
 */
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from 'react';

export type ToastTone = 'info' | 'success' | 'error';

interface ToastItem {
  id: number;
  tone: ToastTone;
  message: string;
}

export interface ToastApi {
  show: (message: string, tone?: ToastTone) => void;
  info: (message: string) => void;
  success: (message: string) => void;
  error: (message: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);
const AUTO_DISMISS_MS = 6000;

export function XToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => setItems((all) => all.filter((t) => t.id !== id)), []);

  const show = useCallback(
    (message: string, tone: ToastTone = 'info') => {
      const id = nextId.current++;
      setItems((all) => [...all.slice(-4), { id, tone, message }]);
      if (tone !== 'error') window.setTimeout(() => dismiss(id), AUTO_DISMISS_MS);
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({ show, info: (m) => show(m, 'info'), success: (m) => show(m, 'success'), error: (m) => show(m, 'error') }),
    [show],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="x-toasts" aria-label="Notifications">
        {items.map((t) => (
          <div key={t.id} className={`x-toast x-toast--${t.tone}`} role={t.tone === 'error' ? 'alert' : 'status'}>
            <span className="x-toast__message">{t.message}</span>
            <button type="button" className="x-toast__close" onClick={() => dismiss(t.id)} aria-label="Dismiss message">
              ×
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useToast must be used inside <XToastProvider>');
  return ctx;
}

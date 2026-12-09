/*
 * Kind: component (layout)
 * Purpose: the frame every signed-in screen sits in: left navigation, the screen itself, the "Prototype" footer and the assistant
 *          sidebar and a run status line while a solver run is active. Starts the shared data polling (policy, pending approvals, jobs) and moves focus to the content on each page change.
 * Used by: App (as the layout route).
 */
import { useEffect, useRef } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { AppDataProvider } from './AppDataProvider';
import { AssistantSidebar } from './AssistantSidebar';
import { NavBar } from './NavBar';
import { RunStatusBar } from './RunStatusBar';

const APP_TITLE = 'Production Planning';

export function AppShell() {
  const { pathname } = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  const first = useRef(true);

  // Each page gets its own browser-tab title, taken from its h1 (WCAG 2.4.2).
  useEffect(() => {
    const h1 = mainRef.current?.querySelector('h1')?.textContent?.trim();
    document.title = h1 ? `${h1} - ${APP_TITLE}` : APP_TITLE;
  });

  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    mainRef.current?.focus();
  }, [pathname]);

  return (
    <AppDataProvider>
      <div className="shell">
        <a href="#main" className="skip-link">
          Skip to main content
        </a>
        <NavBar />
        <div className="shell__center">
          <main id="main" ref={mainRef} tabIndex={-1} className="shell__main">
            <Outlet />
          </main>
          <RunStatusBar />
          <footer className="footer">Prototype</footer>
        </div>
        <AssistantSidebar />
      </div>
    </AppDataProvider>
  );
}

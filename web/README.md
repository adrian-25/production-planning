# MOZ/RSA Planning Assistant: web front end (prototype)

React 18 + TypeScript (strict) + Vite. It talks to the FastAPI backend in `../api` and shows only what the API returns: the UI never
calculates a planning number. Stack and screens are in `../docs/PHASE3_STACK.md`.

## Run it

Start the API (from the project root, bash on Windows; use a temp database for experiments):

```bash
APP_ENV=local MOZ_SEED_DEV_USERS=1 MOZ_INLINE_WORKER=1 MOZ_DB_URL=sqlite:///<some temp path>/dev.db \
  .venv/Scripts/python.exe -m uvicorn app.main:app --app-dir api --port 8000
```

Then the web app (Node 20 or newer):

```bash
cd web
npm install          # exact versions come from package-lock.json
npm run dev          # http://localhost:5173
```

Dev logins are in `../config/dev_users.json` (approver, planner and viewer). Passwords are not repeated here or in any code or test.

| Command | What it does |
|---|---|
| `npm run dev` | Vite dev server with the `/api` proxy |
| `npm run lint` | ESLint (includes the "no raw button/input/select/textarea/table outside `src/ui`" rule and the import rule for screens and components) |
| `npm run typecheck` | `tsc --noEmit`, strict |
| `npm test` | Vitest (jsdom, Testing Library). Add `-- --coverage` for the coverage report; the build fails below 90 % statements, branches, functions and lines |
| `npm run build` | typecheck, then `vite build` into `dist/` |

Cypress is not set up (no Cypress binary was installed for this prototype).

## How the browser reaches the API (same origin)

The browser always calls `/api/...`. The session is an httpOnly cookie set by the API; the app never stores a token and never uses
`localStorage` (only `sessionStorage` remembers whether the assistant panel is open). Every request is sent with
`credentials: 'same-origin'`, and every non-GET request carries `X-Requested-With: moz-web`, which the API requires.

**Dev:** `vite.config.ts` proxies `/api` to `http://localhost:8000` and strips the `/api` prefix.

**Production (nginx, same origin):** serve `dist/` and forward `/api/` to the API. The trailing slash on `proxy_pass` strips the prefix.
Buffering must be off for the assistant's Server-Sent Events.

```nginx
server {
    listen 443 ssl;
    server_name planner.example.com;

    root /usr/share/nginx/html;            # the contents of web/dist
    index index.html;

    location /api/ {
        proxy_pass http://127.0.0.1:8000/;  # trailing slash: /api/runs -> /runs
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;                # Server-Sent Events from the assistant
        proxy_cache off;
        proxy_read_timeout 3600s;           # a long answer must not be cut off
        client_max_body_size 60m;           # input uploads (the API limit is MOZ_MAX_UPLOAD_MB, 50 by default)
    }

    location / {
        try_files $uri /index.html;         # client-side routes (/runs, /changes, ...)
    }
}
```

Set `MOZ_COOKIE_SECURE=1` on the API when it is served over HTTPS.

## The UI adapter (`src/ui`)

`src/ui` is a **temporary** stand-in for `@godrej-consumer-products-gcpl/shared-ui`, which cannot be installed from this machine.
Screens import only `react`, `react-dom`, `react-router-dom` and local modules, and take every UI part from `src/ui` (`XButton`,
`XInput`, `XSelect`, `XTextArea`, `XTable`, `XCard`, `XDialog`, `XTabs`, `XToastProvider`/`useToast`, `XBadge`, `XSpinner`,
`XPageTitle`). See `src/ui/README.md` for how to swap in the real package.

## Layout

```
src/
  api/         client.ts (the only fetch), endpoints.ts (one function per endpoint), types.ts
  ui/          the adapter described above
  screens/     Sign in, Inputs, Runs, Run detail, Compare, Changes, Approvals, Audit
  components/  app shell, navigation, assistant sidebar, approval card, diff table, sheet viewer, ...
  hooks/       useQuery (loading, error toast, polling), useAuth, useAppData, useAssistant, useSessionFlag
  lib/         sse.ts (SSE parser), markdown.ts (markdown-lite), format.ts, labels.ts, runs.ts
  theme.css / theme.ts   the single theme (Godrej black and white, Gi Sans fonts with Arial fallback)
  test/        mocked-API helpers (tests never call a real server)
```

Every component, hook and library file starts with a short comment block: Kind / Purpose / Used by.

## Rules the code follows

- Brand: black and white only; green, amber and red appear only on status badges, always with text. Titles use
  `"Gi Sans Display SemiBold"`, body text `"Gi Sans Text"`, fallback Arial. No bold weights are set (emphasis uses the title font),
  and text is left-aligned.
- Roles: buttons a role may not use are disabled with the reason shown next to them. The API is the real guard and its 403 / 409
  messages are shown as they come.
- Material views (Material_Bottlenecks, Component_Traceability, any `Material_*` sheet, the material block of a summary and the
  material bottlenecks in Compare) show the banner from `GET /policy` above them.
- Preview runs are labelled "Preview (summary only, no workbook, no cause buckets)". Inputs whose name starts with SYNTHETIC show a
  "SYNTHETIC test data" badge.
- Every screen has a "Prototype" footer.

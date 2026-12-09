# UI adapter (temporary)

This folder is a **temporary stand-in** for the GCPL shared-ui package
(`@godrej-consumer-products-gcpl/shared-ui`). That package cannot be installed from this machine (the registry answers 404
without access), so the components here are plain React + CSS that copy its component names and the props the screens need:

`XButton`, `XInput`, `XSelect`, `XTextArea`, `XTable`, `XCard`, `XDialog`, `XTabs`, `XToastProvider` / `useToast`, `XBadge`,
`XSpinner`, `XPageTitle`.

Rules that keep the later swap small:

- Screens and components import UI parts only from `src/ui` (`import { XButton } from '../ui'`), never from a file inside it.
- Raw `<button>`, `<input>`, `<select>`, `<textarea>` and `<table>` are written only in this folder. ESLint enforces it
  (`no-restricted-syntax` in `eslint.config.js`).
- Colours, fonts and spacing come from `src/theme.css` (tokens mirrored in `src/theme.ts`).

When access to the real package is set up: install it, change `index.ts` to re-export the package's components (adapting prop
names where they differ, for example `options` on `XSelect` or `disabledReason` on `XButton`), delete the other files here,
and keep the tests: they query by role and label, not by class name.

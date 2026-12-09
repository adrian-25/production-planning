/*
 * THE theme file (TypeScript side). Same values as theme.css, for code that needs a token (for example a chart).
 * theme.test.ts fails if the two files drift apart.
 * Used by: theme.test.ts (and any code that needs a token as a value).
 */
export const theme = {
  color: {
    primary: '#141414',
    secondary: '#717171',
    tertiary: '#424242',
    grey1: '#A0A0A0',
    grey2: '#CFCFCF',
    grey3: '#E6E6E6',
    white: '#FFFFFF',
    // Glow behind the assistant. Neutral by default. Alternative after brand approval: '#3FE0C5' (the teal-green of the reference).
    assistantGlow: '#E6E6E6',
  },
  radius: { bubble: '18px', pill: '999px' },
  orb: { drift: '36s', swirl: '7s', pulse: '2.4s', tilt: '9s' },
  font: {
    title: '"Gi Sans Display SemiBold"',
    body: '"Gi Sans Text"',
    fallback: 'sans-serif',
  },
} as const;

export type Theme = typeof theme;

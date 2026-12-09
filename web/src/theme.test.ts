import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { theme } from './theme';

const css = readFileSync(resolve(process.cwd(), 'src/theme.css'), 'utf8').toLowerCase();

describe('theme tokens', () => {
  it('keeps theme.ts colours identical to theme.css', () => {
    for (const hex of Object.values(theme.color)) {
      expect(css).toContain(hex.toLowerCase());
    }
  });

  it('keeps the assistant radius and orb timing tokens identical in both files', () => {
    expect(css).toContain(`--radius-bubble: ${theme.radius.bubble}`);
    expect(css).toContain(`--radius-pill: ${theme.radius.pill}`);
    for (const [name, value] of Object.entries(theme.orb)) expect(css).toContain(`--orb-${name}: ${value}`);
  });

  it('glows neutral white-grey by default; the teal-green of the reference stays a comment until brand approval', () => {
    expect(css).toMatch(/--assistant-glow:\s*#e6e6e6/);
    expect(css).not.toMatch(/^\s*--assistant-glow:\s*#3fe0c5/m);
    expect(css).toContain('#3fe0c5');
    expect(theme.color.assistantGlow).toBe('#E6E6E6');
  });

  it('names the Godrej fonts exactly and never falls back to Arial', () => {
    expect(css).toContain(theme.font.title.toLowerCase());
    expect(css).toContain(theme.font.body.toLowerCase());
    expect(css).not.toContain('arial');
  });

  it('never sets a bold font weight', () => {
    expect(css).not.toMatch(/font-weight:\s*(bold|[6-9]00)/);
  });

  it('never justifies text', () => {
    expect(css).not.toContain('justify');
  });
});

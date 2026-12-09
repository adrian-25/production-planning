import js from '@eslint/js';
import globals from 'globals';
import jsxA11y from 'eslint-plugin-jsx-a11y';
import reactHooks from 'eslint-plugin-react-hooks';
import tseslint from 'typescript-eslint';

// Raw form/table elements are only allowed inside the UI adapter (src/ui). Screens and components use the X* wrappers,
// so swapping in the real GCPL shared-ui package later is a one-folder change.
const rawElements = ['button', 'input', 'select', 'textarea', 'table'];
const rawElementRules = rawElements.map((name) => ({
  selector: `JSXOpeningElement[name.name='${name}']`,
  message: `Do not use a raw <${name}>. Use the matching X* component from 'src/ui' (see src/ui/README.md).`,
}));

export default tseslint.config(
  { ignores: ['dist', 'coverage', 'node_modules', 'e2e-results', 'playwright-report'] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  jsxA11y.flatConfigs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: { globals: { ...globals.browser } },
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      '@typescript-eslint/no-explicit-any': 'error',
      '@typescript-eslint/ban-ts-comment': 'error',
      'react-hooks/set-state-in-effect': 'off',
    },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/ui/**', 'src/**/*.test.{ts,tsx}', 'src/test/**'],
    rules: { 'no-restricted-syntax': ['error', ...rawElementRules] },
  },
  {
    // Screens and components import only react, react-dom, react-router-dom and local modules (the local UI adapter included).
    files: ['src/screens/**/*.{ts,tsx}', 'src/components/**/*.{ts,tsx}'],
    ignores: ['src/**/*.test.{ts,tsx}'],
    rules: {
      'no-restricted-imports': ['error', {
        patterns: [{
          regex: '^(?!react$|react-dom(/|$)|react-router-dom$|[.]{1,2}(/|$)).*',
          message: 'Screens and components may import only react, react-dom, react-router-dom and local modules (use ../ui for UI parts).',
        }],
      }],
    },
  },
  {
    // Tests index into arrays they have just asserted on; a non-null assertion there is clearer than a guard.
    files: ['src/**/*.test.{ts,tsx}', 'src/test/**'],
    rules: { '@typescript-eslint/no-non-null-assertion': 'off' },
  },
  {
    files: ['*.config.{js,ts}', 'vite.config.ts'],
    languageOptions: { globals: { ...globals.node } },
  },
);

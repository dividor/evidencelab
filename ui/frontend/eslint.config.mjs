import { defineConfig, globalIgnores } from 'eslint/config';
import tseslint from 'typescript-eslint';
import reactHooks from 'eslint-plugin-react-hooks';
import security from 'eslint-plugin-security';
import sonarjs from 'eslint-plugin-sonarjs';
import globals from 'globals';

// `npm run lint`: the checks Create React App ran on every build, kept when
// the app moved to Vite. They are the eslint-plugin-security rules, the
// SonarJS rules (cognitive complexity of at most 20 per function), and the
// rules of React hooks.
//
// The plugins' newer "recommended" sets are far larger: SonarJS 4 turns on
// 230 rules where 0.25 had 30 (and drops no-duplicate-string), and React
// Hooks 7 adds the React Compiler's rules. The rules below are the ones the
// build enforced before, by name, so moving to Vite neither drops a check nor
// adds a few hundred findings in the same change. Adopting the larger sets is
// a separate decision.

// eslint-plugin-sonarjs 0.25.1's recommended rules, which Create React App's
// build ran (elseif-without-else and no-inverted-boolean-check were off).
// The one SonarJS has since dropped, no-one-iteration-loop, is ESLint's own
// no-unreachable-loop below, as the SonarJS README says.
const SONARJS_RULES = [
  'max-switch-cases',
  'no-all-duplicated-branches',
  'no-collapsible-if',
  'no-collection-size-mischeck',
  'no-duplicate-string',
  'no-duplicated-branches',
  'no-element-overwrite',
  'no-empty-collection',
  'no-extra-arguments',
  'no-gratuitous-expressions',
  'no-identical-conditions',
  'no-identical-expressions',
  'no-identical-functions',
  'no-ignored-return',
  'no-nested-switch',
  'no-nested-template-literals',
  'no-redundant-boolean',
  'no-redundant-jump',
  'no-same-line-conditional',
  'no-small-switch',
  'no-unused-collection',
  'no-use-of-empty-return-value',
  'no-useless-catch',
  'non-existent-operator',
  'prefer-immediate-return',
  'prefer-object-literal',
  'prefer-single-boolean-return',
  'prefer-while',
];

export default defineConfig(
  // Built and copied files, not source.
  globalIgnores(['build/', 'public/']),
  {
    files: ['**/*.{js,jsx,mjs,cjs,ts,tsx}'],
    plugins: { 'react-hooks': reactHooks, sonarjs },
    languageOptions: {
      parser: tseslint.parser,
      ecmaVersion: 'latest',
      sourceType: 'module',
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: { ...globals.browser },
    },
    rules: {
      ...Object.fromEntries(SONARJS_RULES.map((rule) => [`sonarjs/${rule}`, 'error'])),
      'sonarjs/cognitive-complexity': ['error', 20],
      'no-unreachable-loop': 'error',
      // As Create React App's eslint-config-react-app set them.
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
    },
  },
  security.configs.recommended,
  {
    rules: {
      'security/detect-object-injection': 'warn',
      'security/detect-non-literal-fs-filename': 'warn',
      'security/detect-eval-with-expression': 'error',
    },
  },
  {
    // Build scripts and their configuration run in Node.
    files: ['scripts/**', '*.config.{js,mjs,ts}'],
    languageOptions: { globals: { ...globals.node } },
  },
  {
    // The unit tests run in Vitest with its globals (vi, describe, test, ...).
    files: ['src/**/*.test.{js,jsx,ts,tsx}', 'src/**/__tests__/**', 'src/tests/**', 'src/setupTests.ts', '__mocks__/**'],
    languageOptions: { globals: { ...globals.node, ...globals.vitest } },
  },
);

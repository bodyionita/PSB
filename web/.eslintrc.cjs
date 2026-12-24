/* Classic ESLint config — strict TS + React hooks rules. */
module.exports = {
  root: true,
  env: { browser: true, es2022: true },
  extends: [
    'eslint:recommended',
    'plugin:@typescript-eslint/recommended',
  ],
  parser: '@typescript-eslint/parser',
  parserOptions: { ecmaVersion: 'latest', sourceType: 'module' },
  plugins: ['@typescript-eslint', 'react-hooks', 'react-refresh'],
  settings: { react: { version: '18.3' } },
  // Config files are linted too: the pre-commit hook rejects a staged file that ESLint ignores.
  ignorePatterns: ['dist', '!.eslintrc.cjs'],
  overrides: [
    { files: ['.eslintrc.cjs', 'vite.config.ts'], env: { node: true } },
    { files: ['*.cjs'], rules: { '@typescript-eslint/no-var-requires': 'off' } },
  ],
  rules: {
    ...require('eslint-plugin-react-hooks').configs.recommended.rules,
    'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
    '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
  },
};

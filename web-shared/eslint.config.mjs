// web-shared has no node_modules of its own: the store's ESLint and plugins lint it (store/package.json "lint").
import { createRequire } from 'node:module'

const require = createRequire(new URL('../store/package.json', import.meta.url))
const js = require('@eslint/js')
const globals = require('globals')
const tseslint = require('typescript-eslint')

export default tseslint.config({
  files: ['**/*.ts'],
  extends: [js.configs.recommended, ...tseslint.configs.recommended],
  languageOptions: { ecmaVersion: 2020, globals: globals.browser },
  rules: {
    // nothing here can import an npm package: there is no node_modules above this folder in the image build
    'no-restricted-imports': ['error', { patterns: [{ regex: '^[^.]', message: 'web-shared imports no npm package.' }] }],
  },
})

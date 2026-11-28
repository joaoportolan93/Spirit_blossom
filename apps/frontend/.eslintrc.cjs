module.exports = {
  root: true,
  env: { browser: true, es2020: true, node: true },
  extends: [
    "eslint:recommended",
    "plugin:react/recommended",
    "plugin:react/jsx-runtime",
    "plugin:react-hooks/recommended",
  ],
  ignorePatterns: ["dist", ".eslintrc.cjs", "e2e"],
  parserOptions: { ecmaVersion: "latest", sourceType: "module" },
  settings: { react: { version: "18.3" } },
  rules: {
    "react/prop-types": "off",
  },
  overrides: [
    {
      files: ["src/config/**"],
      rules: {
        "no-restricted-imports": [
          "error",
          {
            patterns: [
              {
                group: ["**/utils/**", "**/services/**", "**/hooks/**", "**/components/**", "**/layouts/**", "**/pages/**", "**/App*"],
                message: "config/ não pode depender de camadas superiores (utils/services/hooks/components/layouts/pages).",
              },
            ],
          },
        ],
      },
    },
    {
      files: ["src/utils/**"],
      rules: {
        "no-restricted-imports": [
          "error",
          {
            patterns: [
              {
                group: ["**/services/**", "**/hooks/**", "**/components/**", "**/layouts/**", "**/pages/**", "**/App*"],
                message: "utils/ deve permanecer puro e não importar services/hooks/components/layouts/pages.",
              },
            ],
          },
        ],
      },
    },
    {
      files: ["src/services/**"],
      rules: {
        "no-restricted-imports": [
          "error",
          {
            patterns: [
              {
                group: ["**/hooks/**", "**/components/**", "**/layouts/**", "**/pages/**", "**/App*"],
                message: "services/ não pode importar camadas de UI (hooks/components/layouts/pages).",
              },
            ],
          },
        ],
      },
    },
    {
      files: ["src/hooks/**"],
      rules: {
        "no-restricted-imports": [
          "error",
          {
            patterns: [
              {
                group: ["**/components/**", "**/layouts/**", "**/pages/**", "**/App*"],
                message: "hooks/ não pode importar components/layouts/pages.",
              },
            ],
          },
        ],
      },
    },
    {
      files: ["src/components/**"],
      rules: {
        "no-restricted-imports": [
          "error",
          {
            patterns: [
              {
                group: ["**/layouts/**", "**/pages/**", "**/App*"],
                message: "components/ não pode importar layouts/pages.",
              },
            ],
          },
        ],
      },
    },
    {
      files: ["src/layouts/**"],
      rules: {
        "no-restricted-imports": [
          "error",
          {
            patterns: [
              {
                group: ["**/pages/**", "**/App*"],
                message: "layouts/ não pode importar pages/.",
              },
            ],
          },
        ],
      },
    },
    {
      files: ["src/test/**"],
      globals: {
        beforeEach: "readonly",
        afterEach: "readonly",
        describe: "readonly",
        it: "readonly",
        expect: "readonly",
        vi: "readonly",
      },
    },
  ],
};

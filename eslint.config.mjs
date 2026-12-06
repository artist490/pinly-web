import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // Не исходники приложения: скрипты/данные/вендор/промо-материалы.
    // public/js — минифицированные inline-скрипты, которые грузит layout.tsx.
    ".cache/**",
    ".shots/**",
    "android/**",
    "docs/**",
    "plugins/**",
    "public/**",
    "continue-on-max-tokens-plugin/**",
  ]),
]);

export default eslintConfig;

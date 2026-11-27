import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    exclude: ["**/node_modules/**", "**/dist/**", "e2e/**"],
    testTimeout: 20000,
    maxWorkers: 2,
    minWorkers: 1,
    css: {
      modules: {
        classNameStrategy: "non-scoped",
      },
    },
  },
});

import { defineConfig } from "vite";

// Modes:
//   npm run dev        → mode "development": the DEV MOCK LAYER answers every API call (sample data).
//   npm run dev:api    → mode "api": no mock; /api goes to the local backend (python app.py api).
//   npm run build      → mode "production": no mock (the mock module is not in the bundle).
//   npm run build:mock → mode "mock": the sample-data build used by development-and-testing/tests/ui (one classic script, so a
//                        test DOM can run it), written to dist-mock/.
export default defineConfig(({ mode }) => {
  const mock = mode === "development" || mode === "mock";
  const proxy: Record<string, string> = mock     // typed: each branch's missing keys are not `undefined` entries
    ? { "/api/pipeline": "http://127.0.0.1:8000", "/api/demo": "http://127.0.0.1:8000" }
    : { "/api": "http://127.0.0.1:8000", "/healthz": "http://127.0.0.1:8000" };
  return {
    define: { __TIVOR_MOCK__: JSON.stringify(mock) },
    server: {
      // Calls to /api and /healthz go to the local backend, so no CORS setup is needed. The developer pages
      // (/dev: /api/pipeline, /api/demo) have no mock, so they always go to the backend (python app.py api).
      proxy,
    },
    build:
      mode === "mock"
        ? {
            outDir: "dist-mock",
            modulePreload: false,
            rollupOptions: { output: { format: "iife", inlineDynamicImports: true } },
          }
        : { outDir: "dist" },
  };
});

import { defineConfig } from "vite";

// Local development: the dashboard's reads (/v1/dashboards/...) and the sign-in calls (/api) go to the local API
// (python app.py live), so no CORS setup is needed. Every page address (/j/<code>, /login) serves the one shell.
// The session cookie is per host, so signing in on the console at localhost also signs in here.
export default defineConfig({
  server: {
    proxy: {
      "/v1": "http://127.0.0.1:8000",
      "/api": "http://127.0.0.1:8000",
      "/healthz": "http://127.0.0.1:8000",
    },
  },
});

/// <reference types="vite/client" />

/** True only in `npm run dev` and `npm run build:mock` (vite.config.ts). False in production builds. */
declare const __TIVOR_MOCK__: boolean;

interface ImportMetaEnv {
  readonly VITE_API_BASE?: string;
}

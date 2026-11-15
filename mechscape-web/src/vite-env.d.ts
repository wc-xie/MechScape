/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Dev bearer token, set by run-dev.bat so the browser is pre-authenticated. */
  readonly VITE_MECHSCAPE_TOKEN?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

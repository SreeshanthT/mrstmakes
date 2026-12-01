/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Where the API lives, e.g. https://api.mrstmakes.com/api/v1; default /api/v1 (same origin, dev proxy). */
  readonly VITE_API_BASE?: string
}

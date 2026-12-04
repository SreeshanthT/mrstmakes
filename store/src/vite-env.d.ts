/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Where the API lives, e.g. https://api.mrstmakes.com/api/v1; default /api/v1 (same origin, dev proxy). */
  readonly VITE_API_BASE?: string
  /** Cloudflare Turnstile site key; empty in development (the backend's development token is used) */
  readonly VITE_TURNSTILE_SITEKEY?: string
  /** WhatsApp number for the "order on WhatsApp instead" link, e.g. 919876543210; hidden when empty */
  readonly VITE_WHATSAPP_NUMBER?: string
}

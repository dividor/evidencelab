/// <reference types="vite/client" />

// The REACT_APP_* settings the page is built with. src/config.ts reads them.
// Vite exposes variables with this prefix (envPrefix in vite.config.ts) and
// writes each value into the page when it builds it. A setting the build
// environment doesn't set is undefined.
interface ImportMetaEnv {
  readonly REACT_APP_API_BASE_URL?: string;
  readonly REACT_APP_API_KEY?: string;
  readonly REACT_APP_BASE_PATH?: string;
  readonly REACT_APP_CONTACT_EMAIL?: string;
  readonly REACT_APP_DEV_FIXTURES?: string;
  readonly REACT_APP_GA_MEASUREMENT_ID?: string;
  readonly REACT_APP_HEATMAP_LIMIT?: string;
  readonly REACT_APP_HOSTING_REGION?: string;
  readonly REACT_APP_OPERATOR_ADDRESS?: string;
  readonly REACT_APP_OPERATOR_NAME?: string;
  readonly REACT_APP_SITE_URL?: string;
  readonly REACT_APP_USER_FEEDBACK?: string;
  readonly REACT_APP_USER_MODULE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

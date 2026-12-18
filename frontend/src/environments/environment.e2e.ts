// Isolated local QA only; never points to the main workspace.
export const environment = {
  production: false,
  apiBaseUrl: 'http://127.0.0.1:8003/api/v1',
  dataMode: 'live' as const,
  storageKey: 'salesway-e2e-data',
};

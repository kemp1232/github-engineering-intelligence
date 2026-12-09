import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import { createQueryClient } from '@/api/queries';
import { App } from '@/App';
import './index.css';

// All data comes from the same-origin Worker API (/api/*), which sits behind Cloudflare Access.
// The bundle holds no credentials, no data and no fixtures. DuckDB-Wasm is intentionally not used:
// every dashboard reads small precomputed JSON datasets (bounded by config/budgets.yml dashboard limits).
const root = document.getElementById('root');
if (root === null) throw new Error('Missing #root element');

createRoot(root).render(
  <StrictMode>
    <BrowserRouter>
      <App client={createQueryClient()} />
    </BrowserRouter>
  </StrictMode>,
);

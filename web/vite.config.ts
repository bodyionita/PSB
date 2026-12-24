import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig, type Connect, type Plugin } from 'vite';

const page = (path: string) => fileURLToPath(new URL(path, import.meta.url));

// Cupa Faraonului (ADR-066) is a second HTML entry, so guests never download the Braindan app. Its
// public URL has no file extension; Caddy maps it in production, this does it for dev and preview.
function cupaPage(): Plugin {
  const rewrite: Connect.NextHandleFunction = (req, _res, next) => {
    const [path, query] = (req.url ?? '').split('?');
    if (path === '/cupa-faraonului' || path === '/cupa-faraonului/') {
      req.url = `/cupa-faraonului/index.html${query ? `?${query}` : ''}`;
    }
    next();
  };
  return {
    name: 'cupa-page',
    configureServer: (server) => void server.middlewares.use(rewrite),
    configurePreviewServer: (server) => void server.middlewares.use(rewrite),
  };
}

const proxy = {
  '/api': {
    target: process.env.VITE_API_PROXY ?? 'http://localhost:8000',
    changeOrigin: true,
  },
};

// Web knows exactly one server fact: the API base URL (ADR-006). In dev we proxy /api to
// the FastAPI service so cookies are same-origin; in prod Caddy serves both from one origin.
export default defineConfig({
  plugins: [react(), cupaPage()],
  build: {
    rollupOptions: {
      input: { main: page('index.html'), cupa: page('cupa-faraonului/index.html') },
    },
  },
  server: { port: 5173, proxy },
});

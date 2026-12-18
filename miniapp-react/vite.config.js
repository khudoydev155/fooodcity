import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'path';
import https from 'node:https';
import dns from 'node:dns';

const ipv6Agent = new https.Agent({
  lookup: (hostname, options, callback) => {
    if (typeof options === 'function') {
      callback = options;
      options = {};
    }
    if (hostname.includes('supabase.co')) {
      return callback(null, [{ address: '2606:4700:440b::ac40:911a', family: 6 }]);
    }
    return dns.lookup(hostname, options, callback);
  }
});

const supabaseTarget = (process.env.VITE_SUPABASE_URL || '').trim();

export default defineConfig({
  plugins: [react()],
  base: '/',
  server: {
    host: '0.0.0.0',
    port: 5173,
    allowedHosts: true,
    hmr: process.env.VITE_TUNNEL_HOST
      ? {
          protocol: 'wss',
          host: process.env.VITE_TUNNEL_HOST,
          clientPort: 443
        }
      : undefined,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/health': 'http://127.0.0.1:8000',
      ...(supabaseTarget
        ? {
            '/supabase-proxy': {
              target: supabaseTarget,
              changeOrigin: true,
              rewrite: (path) => path.replace(/^\/supabase-proxy/, ''),
              agent: ipv6Agent
            }
          }
        : {})
    }
  },
  build: {
    rollupOptions: {
      input: {
        main: resolve(__dirname, 'index.html'),
        admin: resolve(__dirname, 'admin.html')
      }
    }
  }
});

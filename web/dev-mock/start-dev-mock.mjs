/**
 * Runs the development-only mock backend + Next.js dev server together (`npm run dev:mock`).
 */
import { spawn } from 'node:child_process';
import path from 'node:path';

const MOCK_PORT = process.env.MOCK_PORT || '8010';
const WEB_PORT = process.env.PORT || '3000';
const MOCK_URL = `http://127.0.0.1:${MOCK_PORT}`;

const webRoot = path.resolve(import.meta.dirname, '..');

const mockProc = spawn('node', ['dev-mock/server.mjs'], {
  cwd: webRoot,
  env: { ...process.env, MOCK_PORT },
  stdio: 'inherit',
});

const nextProc = spawn(
  path.join(webRoot, 'node_modules', '.bin', 'next'),
  ['dev', '--turbopack', '--port', WEB_PORT],
  {
    cwd: webRoot,
    env: {
      ...process.env,
      BACKEND_INTERNAL_URL: MOCK_URL,
      NEXT_PUBLIC_API_BASE: MOCK_URL,
      NEXT_PUBLIC_SITE_URL: `http://localhost:${WEB_PORT}`,
    },
    stdio: 'inherit',
  },
);

function shutdown(code = 0) {
  if (!mockProc.killed) mockProc.kill('SIGTERM');
  if (!nextProc.killed) nextProc.kill('SIGTERM');
  process.exit(code);
}

process.on('SIGINT', () => shutdown(0));
process.on('SIGTERM', () => shutdown(0));

mockProc.on('exit', (code) => {
  if (code !== null && code !== 0) shutdown(code);
});
nextProc.on('exit', (code) => {
  shutdown(code ?? 0);
});

import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import zlib from 'node:zlib';

const nextDir = path.resolve(process.cwd(), '.next');
const buildManifestPath = path.join(nextDir, 'build-manifest.json');
const appServerDir = path.join(nextDir, 'server', 'app');

if (!fs.existsSync(buildManifestPath)) {
  console.error('Missing .next/build-manifest.json — run next build first.');
  process.exit(1);
}

const buildManifest = JSON.parse(fs.readFileSync(buildManifestPath, 'utf8'));
const sharedJsFiles = new Set([
  ...(buildManifest.polyfillFiles || []),
  ...(buildManifest.rootMainFiles || []),
]);

function walkManifests(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkManifests(full, out);
    } else if (entry.name === 'page_client-reference-manifest.js') {
      out.push(full);
    }
  }
  return out;
}

const sizeCache = new Map();
function measureChunk(relChunkPath) {
  const clean = relChunkPath.replace(/^\/_next\//, '');
  if (sizeCache.has(clean)) return sizeCache.get(clean);
  const abs = path.join(nextDir, clean);
  if (!fs.existsSync(abs)) {
    const zero = { raw: 0, gzip: 0 };
    sizeCache.set(clean, zero);
    return zero;
  }
  const buf = fs.readFileSync(abs);
  const info = { raw: buf.length, gzip: zlib.gzipSync(buf).length };
  sizeCache.set(clean, info);
  return info;
}

function kb(bytes) {
  return `${(bytes / 1024).toFixed(1)} KB`;
}

let sharedRaw = 0;
let sharedGzip = 0;
for (const file of sharedJsFiles) {
  const s = measureChunk(file);
  sharedRaw += s.raw;
  sharedGzip += s.gzip;
}

console.log(`Shared baseline JS (polyfills + rootMain): ${kb(sharedRaw)} raw / ${kb(sharedGzip)} gzip`);
console.log('');
console.log('Route | First Load JS (gzip) | First Load JS (raw) | >150 KB gzip?');
console.log('--- | --- | --- | ---');

const manifests = walkManifests(appServerDir).sort();
for (const manifestFile of manifests) {
  const sandbox = { globalThis: {} };
  vm.runInNewContext(fs.readFileSync(manifestFile, 'utf8'), sandbox);
  const rscMap = sandbox.globalThis.__RSC_MANIFEST || {};
  for (const [routeKey, manifest] of Object.entries(rscMap)) {
    const chunkSet = new Set(sharedJsFiles);
    const entryFiles = manifest.entryJSFiles || {};
    for (const files of Object.values(entryFiles)) {
      for (const f of files) chunkSet.add(f);
    }
    const clientMods = manifest.clientModules || {};
    for (const mod of Object.values(clientMods)) {
      if (mod && Array.isArray(mod.chunks)) {
        for (const c of mod.chunks) chunkSet.add(c);
      }
    }

    let rawTotal = 0;
    let gzipTotal = 0;
    for (const chunk of chunkSet) {
      if (!chunk.endsWith('.js')) continue;
      const s = measureChunk(chunk);
      rawTotal += s.raw;
      gzipTotal += s.gzip;
    }

    const displayRoute = routeKey.replace(/\/page$/, '') || '/';
    const flagged = gzipTotal > 150 * 1024 ? 'FLAG (>150 KB)' : 'OK';
    console.log(`${displayRoute} | ${kb(gzipTotal)} | ${kb(rawTotal)} | ${flagged}`);
  }
}

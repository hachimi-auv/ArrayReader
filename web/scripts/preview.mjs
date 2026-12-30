// Static subpath preview server used by npm run preview and E2E.
// Serves dist/ only at /ArrayReader/ with correct MIME types and SPA fallback.
import http from 'node:http';
import { createReadStream, existsSync, statSync } from 'node:fs';
import { extname, join, normalize, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(fileURLToPath(new URL('../', import.meta.url)));
const dist = resolve(root, 'dist');
const base = '/ArrayReader/';
const port = Number(process.env.PORT || 4173);
const host = process.env.HOST || '127.0.0.1';
const mime = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.webmanifest': 'application/manifest+json; charset=utf-8',
  '.png': 'image/png', '.ico': 'image/x-icon', '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8', '.bin': 'application/octet-stream'
};

if (!existsSync(join(dist, 'index.html'))) {
  console.error('dist/index.html missing. Run npm run build first.');
  process.exit(1);
}

const server = http.createServer((req, res) => {
  try {
    const url = new URL(req.url || '/', `http://${host}:${port}`);
    if (url.pathname === '/' || url.pathname === base.slice(0, -1)) {
      res.writeHead(302, { Location: base });
      res.end();
      return;
    }
    if (!url.pathname.startsWith(base)) {
      res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
      res.end('Not found (site is served under /ArrayReader/)');
      return;
    }
    let rel = decodeURIComponent(url.pathname.slice(base.length));
    if (!rel || rel.endsWith('/')) rel += 'index.html';
    let file = normalize(join(dist, rel));
    if (!file.startsWith(dist + sep) && file !== dist) {
      res.writeHead(403); res.end('Forbidden'); return;
    }
    if (!existsSync(file) || !statSync(file).isFile()) {
      if (rel === 'index.html' || !extname(rel)) {
        file = join(dist, 'index.html');
      } else {
        res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
        res.end('Not found');
        return;
      }
    }
    const type = mime[extname(file).toLowerCase()] || 'application/octet-stream';
    const noCache = rel === 'index.html' || rel === 'sw.js' || rel.endsWith('.webmanifest');
    res.writeHead(200, {
      'Content-Type': type,
      'Content-Length': statSync(file).size,
      'Cache-Control': noCache ? 'no-cache' : 'public, max-age=31536000, immutable',
      'X-Content-Type-Options': 'nosniff',
      'Service-Worker-Allowed': base
    });
    createReadStream(file).pipe(res);
  } catch (error) {
    res.writeHead(500, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end(String(error));
  }
});
server.listen(port, host, () => console.log(`ArrayReader Web preview: http://${host}:${port}${base}`));

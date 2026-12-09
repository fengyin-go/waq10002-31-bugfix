// Minimal static server for the production build with SPA fallback.
// Usage: node serve.mjs <distDir> <port>
import http from 'node:http'
import { readFile, stat } from 'node:fs/promises'
import { join, normalize, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { dirname } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const distDir = process.argv[2] ?? join(here, '..', '..', 'workspace', 'frontend', 'dist')
const port = Number(process.argv[3] ?? 4173)

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
}

const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, `http://127.0.0.1:${port}`)
    let pathname = decodeURIComponent(url.pathname)
    let filePath = normalize(join(distDir, pathname))
    if (!filePath.startsWith(normalize(distDir))) {
      res.writeHead(403); res.end('forbidden'); return
    }
    let info
    try {
      info = await stat(filePath)
    } catch {
      filePath = join(distDir, 'index.html')
      info = await stat(filePath)
    }
    if (info.isDirectory()) filePath = join(filePath, 'index.html')
    const data = await readFile(filePath)
    res.writeHead(200, { 'Content-Type': MIME[extname(filePath)] ?? 'application/octet-stream' })
    res.end(data)
  } catch (err) {
    res.writeHead(500); res.end(String(err))
  }
})

server.listen(port, '127.0.0.1', () => {
  console.log(`serving ${distDir} on http://127.0.0.1:${port}`)
})

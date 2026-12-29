import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'node:path'
import os from 'node:os'

// This machine's own current LAN/Tailscale addresses and <hostname>.local, read when the dev server starts,
// so a new address after a power cut works without editing anything (app.py does the same).
function ownHosts() {
  const skip = /^(docker|br-|veth|virbr|lxc)/
  const addrs = Object.entries(os.networkInterfaces())
    .filter(([name]) => !skip.test(name))
    .flatMap(([, list]) => list || [])
    .filter((a) => a.family === 'IPv4' && !a.internal)
    .map((a) => a.address)
  const host = os.hostname().split('.')[0].toLowerCase()
  return host ? [...addrs, `${host}.local`] : addrs
}

export default defineConfig(({ mode }) => {
  // LAN / Tailscale addresses the site may be opened at: DEV_HOSTS from the repo's .env (comma-separated),
  // the same list app.py uses. The 'DEV_HOSTS' prefix means only that one line is read, and it never
  // reaches the browser (only VITE_* variables do).
  const env = loadEnv(mode, path.resolve(import.meta.dirname, '..'), 'DEV_HOSTS')
  const devHosts = [...new Set([
    ...ownHosts(),
    ...(env.DEV_HOSTS || '').split(',').map((h) => h.trim()).filter(Boolean),
  ])]

  return {
    plugins: [react(), tailwindcss()],
    build: {
      rolldownOptions: {
        output: {
          // Split the big libraries into their own files: the browser caches them between deploys (they rarely
          // change) and the app's own file stays small, so a normal deploy re-downloads far less.
          codeSplitting: {
            groups: [
              { name: 'charts', test: /node_modules[\\/](chart\.js|react-chartjs-2)/ },
              { name: 'react', test: /node_modules[\\/](react|react-dom|react-router|react-router-dom|scheduler)[\\/]/ },
            ],
          },
        },
      },
    },
    // Dev server (npm run dev) — separate port so it never fights the live service
    server: {
      // This computer only. To open it from a phone on the home network: npm run dev:lan
      host: 'localhost',
      port: 5173,
      strictPort: true,
      allowedHosts: ['localhost', ...devHosts],
    },
    // Preview server (the old systemd service, before Caddy) — serves the production build
    preview: {
      host: '0.0.0.0',
      port: 5180,
      strictPort: true,
      allowedHosts: ['buyndermarket.com', 'www.buyndermarket.com', 'localhost', ...devHosts],
    },
  }
})

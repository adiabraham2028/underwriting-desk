import { build } from 'vite'
import { readFileSync } from 'node:fs'
const manifest = JSON.parse(readFileSync(new URL('../edition.json', import.meta.url)))
process.env.VITE_DESKTOP = '1'
process.env.VITE_PRODUCT = manifest.product
await build({ build: { outDir: '../ui', emptyOutDir: true } })

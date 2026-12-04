import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// base "./" so the built site works from any folder or static host.
export default defineConfig({
  base: './',
  plugins: [react()],
  // The build also renders the page to HTML in Node (scripts/prerender.mjs); bundle GSAP into that
  // server build rather than loading it from node_modules at run time.
  ssr: { noExternal: ['gsap'] },
})

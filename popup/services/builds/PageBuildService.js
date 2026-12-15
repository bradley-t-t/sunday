// Compiles the windows' pages (views/chats/ChatView.tsx and views/devices/DeviceView.tsx) into the files
// the app ships beside each page's HTML. One classic script each, because Chromium loads no module from a
// file: address.
const path = require("path");

const popup = path.join(__dirname, "..", "..");
const PAGES = [["chats", "ChatView"], ["devices", "DeviceView"]];

(async () => {
  const [{ build }, { default: react }, { default: tailwind }] = await Promise.all([
    import("vite"), import("@vitejs/plugin-react"), import("@tailwindcss/vite")]);
  for (const [folder, name] of PAGES) {
    const dir = path.join(popup, "views", folder);
    await build({
      configFile: false,
      root: popup,
      base: "./",
      publicDir: false,
      logLevel: "warn",
      plugins: [react(), tailwind()],
      resolve: { alias: { "@": popup } },
      build: {
        outDir: dir,
        emptyOutDir: false,         // the sources are in the same folder
        assetsInlineLimit: 0,
        target: "chrome140",
        chunkSizeWarningLimit: 4096,
        modulePreload: false,
        cssCodeSplit: false,        // otherwise the styles end up inside the script
        rollupOptions: {
          input: path.join(dir, `${name}.tsx`),
          output: {
            format: "iife",
            entryFileNames: `${name}.min.js`,
            assetFileNames: (asset) => (asset.names[0]?.endsWith(".css") ? `${name}.min.css` : "fonts/[name][extname]"),
          },
        },
      },
    });
  }
})().catch((e) => { console.error(e); process.exit(1); });

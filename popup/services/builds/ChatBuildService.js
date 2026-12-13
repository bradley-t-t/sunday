// Compiles the chat window's page (views/chats/ChatView.tsx) into the files the app ships beside
// ChatView.html. One classic script, because Chromium loads no module from a file: address.
const path = require("path");

const popup = path.join(__dirname, "..", "..");
const chats = path.join(popup, "views", "chats");

(async () => {
  const [{ build }, { default: react }, { default: tailwind }] = await Promise.all([
    import("vite"), import("@vitejs/plugin-react"), import("@tailwindcss/vite")]);
  await build({
    configFile: false,
    root: popup,
    base: "./",
    publicDir: false,
    logLevel: "warn",
    plugins: [react(), tailwind()],
    resolve: { alias: { "@": popup } },
    build: {
      outDir: chats,
      emptyOutDir: false,         // the sources are in the same folder
      assetsInlineLimit: 0,
      target: "chrome140",
      chunkSizeWarningLimit: 4096,
      modulePreload: false,
      cssCodeSplit: false,        // otherwise the styles end up inside the script
      rollupOptions: {
        input: path.join(chats, "ChatView.tsx"),
        output: {
          format: "iife",
          entryFileNames: "ChatView.min.js",
          assetFileNames: (asset) => (asset.names[0]?.endsWith(".css") ? "ChatView.min.css" : "fonts/[name][extname]"),
        },
      },
    },
  });
})().catch((e) => { console.error(e); process.exit(1); });

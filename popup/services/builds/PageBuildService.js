// Compiles the windows' pages (views/chats/ChatView.tsx and views/devices/DeviceView.tsx) into the files
// the app ships beside each page's HTML. One classic script each, because Chromium loads no module from a
// file: address.
// A color kept by hand anywhere else must be the one in ReactorParts.js, or nothing is built.
const fs = require("fs");
const path = require("path");

const popup = path.join(__dirname, "..", "..");
const PAGES = [["chats", "ChatView"], ["devices", "DeviceView"]];

const COLORS = ["owner", "sunday", "thinking", "needs", "finished", "trouble"];   // HEX's order

function checkColors() {
  require(path.join(popup, "components", "drawings", "ReactorParts.js"));
  const { black, white } = globalThis.Reactor.HEX;
  const read = (...parts) => fs.readFileSync(path.join(popup, ...parts), "utf8").toLowerCase();
  const ios = ["..", "clients", "ios"];
  const css = read("styles", "ChatTheme.css");
  const swift = read(...ios, "app-group", "constants", "themes", "ThemeConstants.swift");
  const accents = JSON.parse(read(...ios, "app", "Assets.xcassets", "AccentColor.colorset", "Contents.json")).colors
    .map(({ color: { components: c } }) => "#" + [c.red, c.green, c.blue].map((v) => v.slice(2)).join(""));
  const wrong = [];
  COLORS.forEach((name, i) => {
    if (!css.includes(`--${name}: light-dark(${white[i]}, ${black[i]})`)) wrong.push(`${name} in ChatTheme.css`);
    if (!swift.includes(`light: 0x${white[i].slice(1)}, dark: 0x${black[i].slice(1)}`)) wrong.push(`${name} in ThemeConstants.swift`);
  });
  if (accents.join() !== [white[1], black[1]].join()) wrong.push("AccentColor.colorset");
  if (wrong.length) throw new Error(`not the color in ReactorParts.js: ${wrong.join(", ")}`);
}

(async () => {
  checkColors();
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

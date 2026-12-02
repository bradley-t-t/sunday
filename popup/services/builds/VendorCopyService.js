// Copies the pages' libraries out of node_modules into vendor/, which ships with the app,
// so the popup and the details sheet draw everything offline and load nothing from the network.
//   node services/builds/VendorCopyService.js
const fs = require("fs");
const path = require("path");
const nm = (p) => path.join(__dirname, "..", "..", "node_modules", p);
const out = (p) => path.join(__dirname, "..", "..", "vendor", p);
const files = [
  ["markdown-it/dist/browser/markdown-it.umd.min.js", "markdown-it.min.js"],
  ["dompurify/dist/purify.min.js", "purify.min.js"],
  ["chart.js/dist/chart.umd.min.js", "chart.umd.min.js"],
  ["@highlightjs/cdn-assets/highlight.min.js", "highlight.min.js"],
];
fs.mkdirSync(out(""), { recursive: true });
for (const [from, to] of files) {
  fs.copyFileSync(nm(from), out(to));
  console.log(`${to}  ${fs.statSync(out(to)).size} bytes`);
}

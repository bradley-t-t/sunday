// Signs with this Mac's Apple Development certificate so macOS keeps the mic and system audio
// permissions across builds; an ad hoc signature loses them, so no certificate fails the build.
const { execFileSync } = require("child_process");
const path = require("path");

exports.default = async function signMac(context) {
  if (context.electronPlatformName !== "darwin") return;
  const found = execFileSync("security", ["find-identity", "-v", "-p", "codesigning"]).toString();
  const identity = (found.match(/"(Apple Development: [^"]+)"/) || [])[1];
  if (!identity) {
    throw new Error("no Apple Development certificate in the keychain: the Mac app is never signed ad hoc");
  }
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`);
  execFileSync("codesign", ["--force", "--deep", "--sign", identity, app], { stdio: "inherit" });
  const rule = execFileSync("codesign", ["-d", "-r-", app], { stdio: ["ignore", "pipe", "pipe"] }).toString();
  if (!rule.includes("certificate leaf")) throw new Error("the Mac app's signature isn't the certificate's");
};

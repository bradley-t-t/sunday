// Signs with the Apple Development certificate so macOS keeps the mic and system audio permissions
// across builds; an ad hoc signature loses them, so no certificate fails the build. Apple revokes one
// Mac's certificate when another Mac asks for its own, and macOS trashes an app signed with a revoked
// one, so a Mac without a usable certificate has the Mac mini sign the build and never asks for one.
const { execFileSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const SIGN_MAC = "trenton-mini";
const GUI_RUN = path.join(__dirname, "..", "..", "..", "clients", "ios", "scripts", "gui-run.sh");
const SSH = ["-o", "ConnectTimeout=20", "-o", "BatchMode=yes", SIGN_MAC];
// A revoked or expired certificate still lists as valid, with a CSSMERR_ note after its name.
const PICK = "security find-identity -v -p codesigning | grep -v CSSMERR_ | awk -F'\"' '/Apple Development/ {print $2; exit}'";
const SIGN = `set -eu
ID=$(${PICK})
[ -n "$ID" ] || { echo "no usable Apple Development certificate in the keychain"; exit 1; }
codesign --force --deep --sign "$ID" "$1"
`;

// The app is about 300 MB and the link can be slow, so the Mac mini keeps the last build it signed
// and rsync sends only what differs, both ways.
const CACHE = "Library/Caches/sunday-sign";

function signOnMini(app) {
  const name = path.basename(app);
  const stage = fs.mkdtempSync(path.join(os.tmpdir(), "sunday-sign-"));
  const copy = (...args) => execFileSync("rsync", ["-ac", "--delete", "-e", `ssh ${SSH.slice(0, -1).join(" ")}`, ...args], { stdio: "inherit" });
  try {
    fs.writeFileSync(path.join(stage, "sign.sh"), SIGN);
    fs.copyFileSync(GUI_RUN, path.join(stage, "gui-run.sh"));
    execFileSync("ssh", [...SSH, `mkdir -p ${CACHE}`]);
    copy(path.join(stage, "sign.sh"), path.join(stage, "gui-run.sh"), `${SIGN_MAC}:${CACHE}/`);
    copy(`${app}/`, `${SIGN_MAC}:${CACHE}/${name}/`);
    execFileSync("ssh", [...SSH, `cd ${CACHE} && zsh gui-run.sh zsh sign.sh ${name}`], { stdio: "inherit" });
    copy(`${SIGN_MAC}:${CACHE}/${name}/`, `${app}/`);
  } finally {
    fs.rmSync(stage, { recursive: true, force: true });
  }
}

exports.default = async function signMac(context) {
  if (context.electronPlatformName !== "darwin") return;
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`);
  if (execFileSync("/bin/sh", ["-c", PICK]).toString().trim()) {
    execFileSync("/bin/sh", ["-c", SIGN, "sign", app], { stdio: "inherit" });
  } else {
    signOnMini(app);
  }
  execFileSync("codesign", ["--verify", "--deep", "--strict", app], { stdio: "inherit" });
  const rule = execFileSync("codesign", ["-d", "-r-", app], { stdio: ["ignore", "pipe", "pipe"] }).toString();
  if (!rule.includes("certificate leaf")) throw new Error("the Mac app's signature isn't the certificate's");
};

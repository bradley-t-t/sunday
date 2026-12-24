// The folder of its own each private reply has while it runs.

const fs = require("fs");
const os = require("os");
const path = require("path");

const PRIVATE_PREFIX = "sunday-private-";
// On the Core it is in memory, never on the disk.
const ROOT = process.platform === "linux" ? "/dev/shm" : os.tmpdir();

module.exports = function chatPrivateHome() {
  // A private reply's own folder holds what Claude Code needs while it runs, and is named for the
  // process that made it. It goes with the reply, and one left by a crash goes with the next sweep.
  const homes = new Set();
  function privateHome() {
    const dir = fs.mkdtempSync(path.join(ROOT, `${PRIVATE_PREFIX}${process.pid}-`));
    homes.add(dir);
    return dir;
  }
  const REMOVE = { recursive: true, force: true, maxRetries: 10, retryDelay: 200 };
  const told = (e) => { if (e) console.warn("removing a private folder failed", e.code); };
  const remove = (dir) => fs.promises.rm(dir, REMOVE).then(() => homes.delete(dir), told);
  const running = (pid) => { try { return !!pid && process.kill(pid, 0); } catch (e) { return e.code === "EPERM"; } };
  // Every private reply's folder whose process is gone.
  function sweep() {
    for (const name of fs.readdirSync(ROOT)) {
      if (!name.startsWith(PRIVATE_PREFIX)) continue;
      if (!running(parseInt(name.slice(PRIVATE_PREFIX.length), 10))) remove(path.join(ROOT, name));
    }
  }

  function removeAll() {
    for (const dir of homes) try { fs.rmSync(dir, REMOVE); } catch (e) { told(e); }
  }

  return { privateHome, remove, sweep, removeAll };
};

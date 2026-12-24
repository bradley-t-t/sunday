// Dictation in the chat window: access to the microphone, the hold that keeps "Sunday" from answering
// what is dictated, and each phrase's words. The window records and cuts the phrases; the Core writes
// them down (phone/CarGateway.py, /chat/dictate and /chat/dictating).

const { ipcMain, session, shell, systemPreferences } = require("electron");

const HOLD_S = 20;                 // how long one call holds the wake word
const RENEW_MS = 8000;
const ENDS = ["destroyed", "render-process-gone", "did-start-loading"];    // the page that was dictating is gone
const MIC_SETTINGS = {
  darwin: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
  win32: "ms-settings:privacy-microphone",
};

module.exports = function startDictation({ chat }) {
  let page = null;                 // the web contents dictating now
  let renewing = null;
  let calls = Promise.resolve();   // one at a time, so a late renewal never follows letting go

  function hold(s) {
    calls = calls.then(async () => {
      if (!!s !== !!page) return;  // stopped or started again since
      await chat.link.ask("/chat/dictating", { s });
    }).catch((e) => console.warn("holding the wake word failed", e.message));
  }

  function letGo() {
    if (!page) return;
    for (const end of ENDS) page.off(end, letGo);
    page = null;
    clearInterval(renewing);
    hold(0);
  }

  function take(contents) {
    if (page) return;
    page = contents;
    for (const end of ENDS) page.on(end, letGo);
    renewing = setInterval(hold, RENEW_MS, HOLD_S);
    hold(HOLD_S);
  }

  // Quitting closes the link, so a hold is let go through it first. The quit doesn't wait for that.
  const { close } = chat.link;
  chat.link.close = () => {
    if (!page) return close();
    letGo();
    calls.then(close);
  };

  async function micAccess() {
    const given = process.platform === "darwin" ? await systemPreferences.askForMediaAccess("microphone")
      : process.platform !== "win32" || !["denied", "restricted"].includes(systemPreferences.getMediaAccessStatus("microphone"));
    if (!given) shell.openExternal(MIC_SETTINGS[process.platform]).catch((e) => console.warn("opening the microphone settings failed", e.message));
    return given;
  }

  // The chat window may hear the microphone and nothing may use a camera. Every other request is granted,
  // as Electron does with no handler.
  session.defaultSession.setPermissionRequestHandler((contents, permission, answer, { mediaTypes = [] }) => {
    if (permission !== "media") return answer(true);
    const chatWindow = chat.window();
    answer(!!chatWindow && contents === chatWindow.webContents && mediaTypes.length > 0 && mediaTypes.every((t) => t === "audio"));
  });

  ipcMain.handle("mic:access", micAccess);
  ipcMain.on("mic:hold", (e, on) => (on ? take(e.sender) : letGo()));
  ipcMain.handle("mic:dictate", (_e, wav) => chat.link.ask("/chat/dictate", Buffer.from(wav)));
};

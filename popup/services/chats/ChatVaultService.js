// The lock on the private chats. One vault key opens them all. It is kept only sealed, under a key made from the
// owner's passphrase on the device it is typed on. Neither the passphrase nor the vault key is ever written down
// or logged, here or anywhere, so nothing on any computer opens a private chat without the owner.

const crypto = require("crypto");
const { promisify } = require("util");

const KEY_LENGTH = 32, IV_LENGTH = 12, TAG_LENGTH = 16, SALT_LENGTH = 32;
const ROUNDS = 2000000;            // about three seconds on the PC for each guess at the passphrase
const PASSPHRASE_MIN = 16;         // the iPhone's is in ChatVaultService.swift

const stretch = promisify(crypto.pbkdf2);

// `what` names the thing sealed, so one can't be put in another's place.
function seal(key, data, what) {
  const iv = crypto.randomBytes(IV_LENGTH);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv).setAAD(Buffer.from(what));
  const body = Buffer.concat([cipher.update(data), cipher.final()]);
  return Buffer.concat([iv, body, cipher.getAuthTag()]);
}

// Throws for another key, another thing, or data that was changed.
function unseal(key, data, what) {
  const end = data.length - TAG_LENGTH;
  const open = crypto.createDecipheriv("aes-256-gcm", key, data.subarray(0, IV_LENGTH), { authTagLength: TAG_LENGTH }).setAAD(Buffer.from(what));
  open.setAuthTag(data.subarray(end));
  return Buffer.concat([open.update(data.subarray(IV_LENGTH, end)), open.final()]);
}

const wrapping = (passphrase, { salt, rounds }) => stretch(passphrase.trim().normalize("NFKC"), Buffer.from(salt, "base64"), rounds, KEY_LENGTH, "sha512");

// A new vault for `passphrase`, and its key.
async function make(passphrase) {
  const key = crypto.randomBytes(KEY_LENGTH);
  const how = { salt: crypto.randomBytes(SALT_LENGTH).toString("base64"), rounds: ROUNDS };
  const sealed = seal(await wrapping(passphrase, how), key, "vault").toString("base64");
  return { vault: { ...how, sealed, check: seal(key, "open", "check").toString("base64") }, key: key.toString("base64") };
}

// The vault's key, or "" for a passphrase that isn't its own.
async function unlock(vault, passphrase) {
  const wrap = await wrapping(passphrase, vault);
  try { return unseal(wrap, Buffer.from(vault.sealed, "base64"), "vault").toString("base64"); } catch (_) { return ""; }
}

// The key's bytes when it opens this vault, null otherwise.
function opened(vault, key) {
  if (!vault || !key) return null;
  try {
    const bytes = Buffer.from(key, "base64");
    unseal(bytes, Buffer.from(vault.check, "base64"), "check");
    return bytes;
  } catch (_) { return null; }
}

module.exports = { KEY_LENGTH, PASSPHRASE_MIN, seal, unseal, make, unlock, opened };

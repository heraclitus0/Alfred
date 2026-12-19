// Alfred <-> your own WhatsApp "(You)" chat.
//
// UNOFFICIAL: this links to your account like WhatsApp Web does. WhatsApp's terms forbid unofficial
// clients and automated messaging, so your number could be banned. Use at your own risk.
//
// Talks to Alfred over stdio, one JSON object per line. stdout is ONLY for that protocol;
// anything meant for a human (the QR code, notes) goes to stderr.
import readline from "node:readline";
import makeWASocket, {
  Browsers, DisconnectReason, fetchLatestBaileysVersion, useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import pino from "pino";
import qrcode from "qrcode-terminal";
import { REPLY_PREFIX, chunk, normalizeJid, selectMessage } from "./filter.js";

const AUTH_DIR = process.env.ALFRED_WA_AUTH_DIR || "./auth";
const TRIGGER = process.env.ALFRED_WA_TRIGGER || "#alfred";
const MAX_REPLIES_PER_HOUR = Number(process.env.ALFRED_WA_MAX_REPLIES_PER_HOUR || 60);
const MIN_GAP_MS = 1500;
const startedAtSec = Math.floor(Date.now() / 1000);

const out = (obj) => process.stdout.write(JSON.stringify(obj) + "\n");
const note = (text) => process.stderr.write(`[WhatsApp] ${text}\n`);

const sentIds = new Set();
const sentTimes = [];
let sock = null;
let selfJid = null;
let ownIds = [];
let lastSend = 0;
let sendChain = Promise.resolve();

function allowedToSend() {
  const hourAgo = Date.now() - 3600_000;
  while (sentTimes.length && sentTimes[0] < hourAgo) sentTimes.shift();
  return sentTimes.length < MAX_REPLIES_PER_HOUR;
}

// Sends are serialised and spaced out so the account behaves like a person, not a script.
function sendToSelf(text) {
  sendChain = sendChain.then(async () => {
    if (!sock || !selfJid) return;
    for (const part of chunk(text)) {
      if (!allowedToSend()) { note("hourly reply limit reached; dropping reply."); return; }
      const wait = Math.max(0, lastSend + MIN_GAP_MS - Date.now()) + Math.random() * 800;
      await new Promise((r) => setTimeout(r, wait));
      const sent = await sock.sendMessage(selfJid, { text: REPLY_PREFIX + part });
      if (sent?.key?.id) sentIds.add(sent.key.id);
      lastSend = Date.now();
      sentTimes.push(lastSend);
    }
  }).catch((err) => note(`send failed: ${err?.message ?? err}`));
}

async function connect() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const { version } = await fetchLatestBaileysVersion();
  sock = makeWASocket({
    version, auth: state, logger: pino({ level: "silent" }),
    browser: Browsers.ubuntu("Alfred"), markOnlineOnConnect: false, syncFullHistory: false,
  });
  sock.ev.on("creds.update", saveCreds);

  sock.ev.on("connection.update", ({ connection, lastDisconnect, qr }) => {
    if (qr) {
      note("Scan this with WhatsApp > Settings > Linked devices > Link a device:");
      qrcode.generate(qr, { small: true }, (art) => process.stderr.write(art + "\n"));
    }
    if (connection === "open") {
      ownIds = [normalizeJid(sock.user?.id), normalizeJid(sock.user?.lid)].filter(Boolean);
      selfJid = ownIds.find((id) => id.endsWith("@s.whatsapp.net")) || ownIds[0];
      out({ type: "ready", me: selfJid });
    }
    if (connection === "close") {
      const code = lastDisconnect?.error?.output?.statusCode;
      if (code === DisconnectReason.loggedOut) {
        out({ type: "status", state: "logged_out" });
        note("Logged out from your phone. Delete the auth folder and link again.");
        process.exit(3);
      }
      out({ type: "status", state: "reconnecting" });
      setTimeout(connect, 3000);
    }
  });

  sock.ev.on("messages.upsert", ({ messages }) => {
    for (const msg of messages) {
      const text = selectMessage(msg, { ownIds, startedAtSec, sentIds, trigger: TRIGGER });
      if (text !== null) out({ type: "message", id: msg.key.id, text });
    }
  });
}

readline.createInterface({ input: process.stdin }).on("line", (line) => {
  let cmd;
  try { cmd = JSON.parse(line); } catch { return; }
  if (cmd?.type === "send" && typeof cmd.text === "string" && cmd.text.trim()) sendToSelf(cmd.text);
  if (cmd?.type === "quit") process.exit(0);
}).on("close", () => process.exit(0));    // Alfred went away: stop too

connect().catch((err) => { note(`fatal: ${err?.message ?? err}`); process.exit(1); });

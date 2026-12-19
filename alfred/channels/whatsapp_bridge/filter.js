// Pure helpers that decide which WhatsApp messages Alfred may ever see.
// Kept separate from index.js so they can be tested without a WhatsApp connection.

export const REPLY_PREFIX = "\u{1F916} *Alfred:* ";   // every reply starts with this, never with the trigger

/** "12345:7@s.whatsapp.net" -> "12345@s.whatsapp.net" (drops the device part). */
export function normalizeJid(jid) {
  if (typeof jid !== "string") return "";
  const at = jid.indexOf("@");
  if (at < 0) return jid;
  const user = jid.slice(0, at).split(":")[0];
  return `${user}${jid.slice(at)}`;
}

/** True only for the chat you have with yourself (phone-number id or the newer @lid id). */
export function isSelfChat(remoteJid, ownIds) {
  const target = normalizeJid(remoteJid);
  return target !== "" && ownIds.filter(Boolean).map(normalizeJid).includes(target);
}

export function extractText(message) {
  if (!message || typeof message !== "object") return "";
  const inner = message.ephemeralMessage?.message ?? message.viewOnceMessage?.message ?? message;
  return inner.conversation ?? inner.extendedTextMessage?.text ?? "";
}

/**
 * "#alfred hello" -> "hello", "#Alfred: review" -> "review", "#alfred" -> "".
 * Anything that does not START with the trigger returns null (including our own replies).
 */
export function parseTrigger(text, trigger = "#alfred") {
  if (typeof text !== "string") return null;
  const t = trigger.toLowerCase();
  const trimmed = text.trimStart();
  if (!trimmed.toLowerCase().startsWith(t)) return null;
  const rest = trimmed.slice(t.length);
  if (rest !== "" && !/^[\s:,\-]/.test(rest)) return null;      // '#alfredo' is not a trigger
  return rest.replace(/^[\s:,\-]+/, "").trim();
}

/**
 * Decide whether to forward a message to Alfred. Returns the command text, or null to ignore.
 * Ignores: other people's chats, groups, old history, our own replies, anything without the trigger.
 */
export function selectMessage(msg, { ownIds, startedAtSec, sentIds, trigger = "#alfred", graceSec = 5 }) {
  const key = msg?.key;
  if (!key || !isSelfChat(key.remoteJid, ownIds)) return null;
  if (key.id && sentIds.has(key.id)) return null;                       // something Alfred sent
  const ts = Number(msg.messageTimestamp?.low ?? msg.messageTimestamp ?? 0);
  if (!ts || ts < startedAtSec - graceSec) return null;                 // history synced at connect time
  const text = extractText(msg.message);
  if (text.startsWith(REPLY_PREFIX)) return null;
  return parseTrigger(text, trigger);
}

/** Split long replies; WhatsApp accepts long messages but they are unreadable. */
export function chunk(text, size = 1500) {
  const out = [];
  let rest = String(text);
  while (rest.length > size) {
    let cut = rest.lastIndexOf("\n", size);
    if (cut < size / 2) cut = size;
    out.push(rest.slice(0, cut));
    rest = rest.slice(cut).replace(/^\n/, "");
  }
  if (rest) out.push(rest);
  return out;
}

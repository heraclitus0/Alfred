import test from "node:test";
import assert from "node:assert/strict";
import { REPLY_PREFIX, chunk, extractText, isSelfChat, normalizeJid, parseTrigger, selectMessage } from "./filter.js";

const OWN = ["911234567890:12@s.whatsapp.net", "99887766@lid"];
const NOW = 1_800_000_000;
const ctx = (extra = {}) => ({ ownIds: OWN, startedAtSec: NOW, sentIds: new Set(), ...extra });
const msg = (text, over = {}) => ({
  key: { remoteJid: "911234567890@s.whatsapp.net", fromMe: true, id: "A1", ...(over.key || {}) },
  messageTimestamp: over.ts ?? NOW + 10,
  message: over.message ?? { conversation: text },
});

test("normalizeJid drops the device suffix", () => {
  assert.equal(normalizeJid("911234567890:12@s.whatsapp.net"), "911234567890@s.whatsapp.net");
  assert.equal(normalizeJid(undefined), "");
});

test("only the self chat counts, by phone id or lid", () => {
  assert.equal(isSelfChat("911234567890@s.whatsapp.net", OWN), true);
  assert.equal(isSelfChat("99887766@lid", OWN), true);
  assert.equal(isSelfChat("919999999999@s.whatsapp.net", OWN), false);
  assert.equal(isSelfChat("120363@g.us", OWN), false);
  assert.equal(isSelfChat("", OWN), false);
});

test("trigger parsing", () => {
  assert.equal(parseTrigger("#alfred hello"), "hello");
  assert.equal(parseTrigger("  #Alfred: review week "), "review week");
  assert.equal(parseTrigger("#alfred"), "");
  assert.equal(parseTrigger("#alfred-brief"), "brief");
  assert.equal(parseTrigger("#alfredo hi"), null);
  assert.equal(parseTrigger("hello #alfred"), null);
  assert.equal(parseTrigger("alfred hello"), null);
  assert.equal(parseTrigger(42), null);
});

test("extractText handles plain, extended and wrapped messages", () => {
  assert.equal(extractText({ conversation: "a" }), "a");
  assert.equal(extractText({ extendedTextMessage: { text: "b" } }), "b");
  assert.equal(extractText({ ephemeralMessage: { message: { conversation: "c" } } }), "c");
  assert.equal(extractText(null), "");
  assert.equal(extractText({ imageMessage: {} }), "");
});

test("selectMessage forwards a trigger in the self chat", () => {
  assert.equal(selectMessage(msg("#alfred how long was I in excel?"), ctx()), "how long was I in excel?");
});

test("selectMessage ignores everything else", () => {
  assert.equal(selectMessage(msg("#alfred hi", { key: { remoteJid: "919999999999@s.whatsapp.net" } }), ctx()), null, "other chat");
  assert.equal(selectMessage(msg("#alfred hi", { key: { remoteJid: "1203@g.us" } }), ctx()), null, "group");
  assert.equal(selectMessage(msg("#alfred hi", { ts: NOW - 3600 }), ctx()), null, "old history");
  assert.equal(selectMessage(msg("just a note to myself"), ctx()), null, "no trigger");
  assert.equal(selectMessage(msg("#alfred hi"), ctx({ sentIds: new Set(["A1"]) })), null, "our own send");
  assert.equal(selectMessage(msg(REPLY_PREFIX + "#alfred do something"), ctx()), null, "our reply prefix");
  assert.equal(selectMessage({ key: {}, message: {} }, ctx()), null, "malformed");
  assert.equal(selectMessage(null, ctx()), null, "null");
});

test("a reply can never trigger Alfred again (no loops)", () => {
  assert.equal(parseTrigger(REPLY_PREFIX + "anything"), null);
  assert.equal(parseTrigger(REPLY_PREFIX + "#alfred anything"), null);
});

test("timestamps given as protobuf Long objects work", () => {
  assert.equal(selectMessage(msg("#alfred hi", { ts: { low: NOW + 5, high: 0 } }), ctx()), "hi");
});

test("chunk splits long text on line breaks", () => {
  assert.deepEqual(chunk("short"), ["short"]);
  const parts = chunk("line\n".repeat(600), 1500);
  assert.ok(parts.length > 1 && parts.every((p) => p.length <= 1500));
  assert.equal(parts.join("\n").replace(/\n+/g, "\n").trim(), "line\n".repeat(600).trim());
});

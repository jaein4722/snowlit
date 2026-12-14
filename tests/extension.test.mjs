// Run with Node 22.12+ from the repository root: node --test tests/extension.test.mjs
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { readFileSync } from "node:fs";
import { getConf, migrateSettings, saveSettings, serverAddress, paperSource } from "../extension/access.js";
import { importUrl } from "../extension/common.js";

function storage() {
  const values = {};
  return {
    values,
    async get(keys) {
      if (typeof keys === "string") keys = [keys];
      if (!Array.isArray(keys)) return { ...keys, ...values };
      return Object.fromEntries(keys.map(k => [k, values[k]]));
    },
    async set(items) { Object.assign(values, items); },
    async remove(key) { delete values[key]; },
  };
}

let requests, calls, tabs;
beforeEach(() => {
  requests = []; calls = []; tabs = [];
  globalThis.chrome = {
    storage: { local: storage(), session: storage(), sync: storage() },
    permissions: {
      async request({ origins }) { requests.push(...origins); return true; },
      async contains() { return true; },
    },
    tabs: { async create(tab) { tabs.push(tab.url); } },
    i18n: { getMessage: key => key, getUILanguage: () => "en" },
  };
  globalThis.fetch = async (url, options) => {
    calls.push({ url, ...options });
    if (options.method === "POST") return Response.json({ id: "sample" });
    return new Response("%PDF-1.7");
  };
});

test("only loopback HTTP hosts are granted at installation", () => {
  const manifest = JSON.parse(readFileSync(new URL("../extension/manifest.json", import.meta.url)));
  assert.deepEqual(manifest.host_permissions, ["http://localhost/*", "http://127.0.0.1/*"]);
  assert.deepEqual(manifest.optional_host_permissions, ["https://*/*"]);
  assert.deepEqual(manifest.permissions, ["activeTab", "contextMenus", "storage"]);
});

test("allow HTTPS and local HTTP, keep the base path and reject unsafe addresses", () => {
  for (const url of ["http://localhost:8765", "http://127.0.0.1:9000", "https://lab.example:8443/reader"]) {
    assert.equal(serverAddress(url + "/"), url);
  }
  for (const url of ["http://lab.example", "http://localhost.example", "https://*.example", "file:///tmp/a",
    "http://localhost@lab.example", "https://lab.example?token=sample", "https://lab.example/#"]) {
    assert.throws(() => serverAddress(url), /invalidServer/);
  }
  assert.throws(() => paperSource("http://lab.example/paper.pdf"), /insecurePdf/);
  assert.throws(() => paperSource("chrome://settings"), /unsupportedPage/);
});

test("arXiv and DOI imports skip host requests and strip tracking parameters", async () => {
  await importUrl("https://arxiv.org/abs/1706.03762?tracking=sample#page=3");
  await importUrl("https://journal.example/doi/10.1234/paper?a=b");
  assert.deepEqual(requests, []);
  assert.deepEqual(calls.map(c => JSON.parse(c.body).query), ["https://arxiv.org/abs/1706.03762", "10.1234/paper"]);
});

test("a PDF request names a single host and never carries the Snowlit token", async () => {
  await saveSettings("https://lab.example", "sample");
  await importUrl("https://press.example:8443/a.pdf", "folder1");
  assert.deepEqual(requests, ["https://press.example/*"]);
  assert.equal(calls[0].credentials, "include");
  assert.equal(calls[0].headers, undefined);
  assert.equal(calls[1].headers["x-snowlit-token"], "sample");
  assert.equal(calls[1].body.get("folder"), "folder1");
  assert.equal(calls[1].body.get("file").name, "paper.pdf");
  assert.ok(calls.every(c => c.redirect === "error"));
  assert.deepEqual(tabs, ["https://lab.example/#/paper/sample"]);
});

test("a denied PDF or revoked server permission stops the import", async () => {
  chrome.permissions.request = async () => false;
  await assert.rejects(importUrl("https://press.example/a.pdf"), /hostDenied/);
  chrome.permissions.contains = async () => false;
  await assert.rejects(importUrl("https://arxiv.org/abs/1706.03762"), /serverPermission/);
  assert.deepEqual(calls, []);
  assert.deepEqual(tabs, []);
});

test("switching servers, clearing the session and migration keep credentials isolated", async () => {
  const server = "https://lab.example";
  await chrome.storage.sync.set({ server, token: "sample", folder: "folder1" });
  await migrateSettings();
  assert.equal(chrome.storage.sync.values.token, undefined);
  assert.equal(chrome.storage.local.values.token, undefined);
  assert.equal((await getConf()).token, "sample");
  await chrome.storage.session.remove("login");
  assert.equal((await getConf()).token, "");
  await saveSettings(server, "sample");
  await chrome.storage.local.set({ server: "https://other.example" });
  assert.equal((await getConf()).token, "");
  await saveSettings(server, "");
  assert.equal((await getConf()).folder, "");
});

test("an old remote HTTP address can be edited but cannot send a token or a paper", async () => {
  await chrome.storage.sync.set({ server: "http://lab.example", token: "sample" });
  await migrateSettings();
  assert.equal(chrome.storage.local.values.server, "http://lab.example");
  assert.equal(chrome.storage.session.values.login, undefined);
  await assert.rejects(importUrl("https://arxiv.org/abs/1706.03762"), /invalidServer/);
  assert.deepEqual(calls, []);
});

test("the context menu and keyboard shortcut use the same restricted import path", async () => {
  let menu, command;
  chrome.action = { setBadgeText() {}, setTitle() {} };
  chrome.runtime = { onInstalled: { addListener() {} }, onMessage: { addListener() {} } };
  chrome.contextMenus = { onClicked: { addListener(f) { menu = f; } } };
  chrome.commands = { onCommand: { addListener(f) { command = f; } } };
  await import("../extension/background.js");
  menu({ menuItemId: "snowlit-link", linkUrl: "https://publisher.example/article.pdf" }, { id: 1 });
  await command("import-current", { id: 2, url: "https://arxiv.org/abs/1706.03762" });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(requests, ["https://publisher.example/*"]);
  assert.equal(tabs.length, 2);
});

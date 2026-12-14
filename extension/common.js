import { getConf, paperSource, requestHost } from "./access.js";

async function call(conf, method, path, body) {
  const headers = { "x-snowlit-lang": chrome.i18n.getUILanguage() };
  if (conf.token) headers["x-snowlit-token"] = conf.token;
  if (body && !(body instanceof FormData)) {
    headers["content-type"] = "application/json";
    body = JSON.stringify(body);
  }
  // Never forward the token or uploaded paper through a server redirect.
  const r = await fetch(conf.server + path, { method, headers, body, redirect: "error" });
  if (!r.ok) {
    let msg = r.status + "";
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}

export const folders = (conf) => call(conf, "GET", "/api/folders");

async function importPaper(conf, source, folder) {
  if (source.query) return call(conf, "POST", "/api/import", { query: source.query, folder: folder || null });

  // Use the browser's existing institutional login. Never send cookies to Snowlit.
  let r;
  try {
    // Ask the user to open the final PDF rather than follow an unapproved host or HTTP redirect.
    r = await fetch(source.pdf.href, { credentials: "include", redirect: "error" });
  } catch {
    throw new Error(chrome.i18n.getMessage("openFinalPdf"));
  }
  if (!r.ok) throw new Error(chrome.i18n.getMessage("downloadFailed", [String(r.status)]));
  const blob = await r.blob();
  if (await blob.slice(0, 4).text() !== "%PDF") throw new Error(chrome.i18n.getMessage("notPdf"));
  const fd = new FormData();
  fd.append("file", blob, "paper.pdf");
  if (folder) fd.append("folder", folder);
  return call(conf, "POST", "/api/import/upload", fd);
}

// Keep one server/token pair throughout the import even if Settings changes in another tab.
export async function importUrl(url, folder) {
  const source = paperSource(realUrl(url));
  if (source.pdf) await requestHost(source.pdf);
  const conf = await getConf();
  const paper = await importPaper(conf, source, folder ?? conf.folder);
  // Keep the extension token out of tab URLs, synced history and the web reader's local storage.
  await chrome.tabs.create({ url: `${conf.server}/#/paper/${encodeURIComponent(paper.id)}` });
  return { duplicate: !!paper.duplicate };
}

/** Chrome's built-in PDF viewer wraps file URLs; unwrap to the real PDF URL. */
export function realUrl(u) {
  try {
    const x = new URL(u);
    if (x.protocol === "chrome-extension:" && x.searchParams.get("file")) return x.searchParams.get("file");
  } catch {}
  return u;
}

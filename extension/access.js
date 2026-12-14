// Match patterns cover every port on one host. Keep the port and any base path in the actual server URL.
export const DEFAULT_SERVER = "http://localhost:8765";

function parseUrl(value) {
  let url;
  try { url = new URL(value); } catch { return null; }
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.hostname.includes("*")) return null;
  return url;
}

function allowed(url) {
  return url.protocol === "https:" || ["localhost", "127.0.0.1"].includes(url.hostname);
}

export function serverAddress(value) {
  const url = parseUrl(value);
  if (!url || !allowed(url) || /[?#]/.test(url.href)) throw new Error(chrome.i18n.getMessage("invalidServer"));
  return url.origin + url.pathname.replace(/\/+$/, "");
}

export function paperSource(value) {
  const url = parseUrl(value);
  if (!url) throw new Error(chrome.i18n.getMessage("unsupportedPage"));
  // Send identifiers without tracking parameters, fragments or signed download URLs.
  if (/(^|\.)arxiv\.org$/.test(url.hostname) && /^\/(abs|pdf)\//i.test(url.pathname)) {
    return { query: url.origin + url.pathname };
  }
  const doi = (url.searchParams.get("doi") || url.pathname).match(/\b10\.\d{4,9}\/.+/i);
  if (doi) return { query: doi[0] };
  if (!allowed(url)) throw new Error(chrome.i18n.getMessage("insecurePdf"));
  return { pdf: url };
}

function hostAccess(url) {
  return { origins: [url.protocol + "//" + url.hostname + "/*"] };
}

// Call directly from a user gesture. Chrome skips the prompt for hosts already granted.
export async function requestHost(url) {
  const ok = await chrome.permissions.request(hostAccess(url));
  if (!ok) throw new Error(chrome.i18n.getMessage("hostDenied", [url.hostname]));
}

export async function getSettings() {
  const { server, folder } = await chrome.storage.local.get({ server: DEFAULT_SERVER, folder: "" });
  const { login } = await chrome.storage.session.get("login");
  return { server, folder, token: login?.server === server ? login.token : "" };
}

export async function saveSettings(server, token) {
  const old = await getSettings();
  if (token) await chrome.storage.session.set({ login: { server, token } });
  else await chrome.storage.session.remove("login");
  await chrome.storage.local.set({ server, folder: server === old.server ? old.folder : "" });
}

function serverAddressOrEmpty(value) {
  try { return serverAddress(value); } catch { return ""; }
}

// Earlier releases synced the server and token. Keep the address for editing, even if it now needs HTTPS.
export async function migrateSettings() {
  const { server, folder, token } = await chrome.storage.sync.get(["server", "folder", "token"]);
  if (server && !(await chrome.storage.local.get("server")).server) {
    await chrome.storage.local.set({ server, folder: folder || "" });
    if (token && serverAddressOrEmpty(server) === server) await chrome.storage.session.set({ login: { server, token } });
  }
  if (token) await chrome.storage.sync.remove("token");
}

export async function getConf() {
  const settings = await getSettings();
  const server = serverAddress(settings.server);
  if (!await chrome.permissions.contains(hostAccess(new URL(server)))) {
    throw new Error(chrome.i18n.getMessage("serverPermission"));
  }
  return { ...settings, server };
}

import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "katex/dist/katex.min.css";
import "./styles.css";
import { api, conn, libraryHealth, readOnlyReason } from "./api";
import { OPEN_SETTINGS } from "./decisions";
import { applyLanguageSetting, t } from "./i18n";
import { applyTheme } from "./theme";

applyTheme();

// The extension opens "#/paper/<id>?token=..."; a link to a home server may carry "/?token=...". Store the
// token and drop it from the URL either way, so it doesn't stay in the address bar or the history.
(() => {
  const [p, q] = location.hash.split("?");
  const sp = new URLSearchParams(q || ""), top = new URLSearchParams(location.search);
  const tok = sp.get("token") || top.get("token");
  if (!tok) return;
  conn.token = tok; sp.delete("token"); top.delete("token");
  history.replaceState(null, "", location.pathname + (top.toString() ? "?" + top : "") + p + (sp.toString() ? "?" + sp : ""));
})();

function TokenGate() {
  const [tok, setTok] = useState("");
  return (
    <div className="center-msg">
      <h2>{t("app.tokenTitle")}</h2>
      <p className="hint">{t("app.tokenHint")}</p>
      <div className="row"><input type="password" value={tok} onChange={(e) => setTok(e.target.value)} placeholder={t("common.token")}
        onKeyDown={(e) => { if (e.key === "Enter") { conn.token = tok; location.reload(); } }} />
        <button onClick={() => { conn.token = tok; location.reload(); }}>{t("common.ok")}</button></div>
    </div>
  );
}
import Library from "./Library";
import Reader from "./Reader";
import Settings, { REOPEN } from "./Settings";
import UpdateBanner from "./UpdateBanner";
import { DialogHost } from "./dialogs";

function useHash() {
  const [h, setH] = useState(location.hash);
  useEffect(() => {
    const on = () => setH(location.hash);
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return h;
}

export const go = (path: string) => { location.hash = path; };

function ImportFromLink({ q }: { q: URLSearchParams }) {
  const [err, setErr] = useState("");
  useEffect(() => {
    const target = q.get("url") || "";
    api.importQuery(target, q.get("folder"))
      .then((p) => go(`/paper/${p.id}`))
      .catch((e) => setErr(String(e.message || e)));
  }, []);
  return (
    <div className="center-msg">
      {err ? <><p className="err">{t("app.importFailed", { message: err })}</p><button onClick={() => go("/")}>{t("app.toLibrary")}</button></>
           : <p><span className="spin" /> {t("app.importing")} <br /><small>{q.get("url")}</small></p>}
    </div>
  );
}

function App() {
  const hash = useHash();
  // Settings comes back after a reload it caused (language, server address), on the section it was on
  const [showSettings, setShowSettings] = useState<string | false>(() => {
    try { const v = sessionStorage.getItem(REOPEN); sessionStorage.removeItem(REOPEN); return v ?? false; } catch { return false; }
  });
  const openSettings = (section?: unknown) => setShowSettings(typeof section === "string" ? section : "");
  // other parts open Settings on a section by an event (decisions.ts openSettings)
  useEffect(() => {
    const open = (e: Event) => openSettings((e as CustomEvent).detail);
    addEventListener(OPEN_SETTINGS, open);
    return () => removeEventListener(OPEN_SETTINGS, open);
  }, []);
  const [needToken, setNeedToken] = useState(false);
  // The language setting lives on the server (per machine); the last one seen is remembered for the first paint,
  // so this reloads only when it changed elsewhere.
  useEffect(() => { api.settings().then((s) => { if (applyLanguageSetting(s.ui_language)) location.reload(); }).catch(() => {}); }, []);
  // 401 = wrong/missing token, 403 = remote access without a server token: both need the token gate.
  // A library written by a newer Snowlit (another device) is opened read-only: say so, and why, on every page.
  const [readOnly, setReadOnly] = useState("");
  useEffect(() => { libraryHealth().then((h) => setReadOnly(readOnlyReason(h)))
    .catch((e) => { if (e.status === 401 || e.status === 403) setNeedToken(true); }); }, []);
  const [path, query] = hash.replace(/^#/, "").split("?");
  const q = new URLSearchParams(query || "");
  if (needToken) return <TokenGate />;
  let page: React.ReactNode;
  const m = path.match(/^\/paper\/([\w-]+)/);
  if (m) page = <Reader key={m[1]} id={m[1]} onSettings={openSettings} />;
  else if (path.startsWith("/import")) page = <ImportFromLink q={q} />;
  else page = <Library onSettings={openSettings} />;
  return (
    <>
      {page}
      {showSettings !== false && <Settings initial={showSettings || undefined} onClose={() => setShowSettings(false)} />}
      {readOnly && <div className="readonly-banner" role="status">{t("app.readOnly", { reason: readOnly })}</div>}
      <UpdateBanner />
      <DialogHost />
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);

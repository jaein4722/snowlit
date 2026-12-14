import { useEffect, useState } from "react";
import AISettings from "./AISettings";
import { api, conn } from "./api";
import { PRESETS } from "./BibPanel";

// House style (docs/CITATION_ENGINE.md): how the venue and the authors are written. [value, label, example]
const VENUES: [string, Key, Key][] = [
  ["dblp", "settings.bibVenueDblp", "settings.bibVenueDblpEx"],
  ["full", "settings.bibVenueFull", "settings.bibVenueFullEx"],
  ["short", "settings.bibVenueShort", "settings.bibVenueShortEx"],
];
const AUTHORS: [string, Key][] = [["first_last", "settings.bibAuthorsFirstLast"], ["last_first", "settings.bibAuthorsLastFirst"]];
const ARXIV: [string, Key][] = [["none", "settings.bibArxivNone"], ["eprint", "settings.bibArxivEprint"], ["note", "settings.bibArxivNoteField"]];
import { applyLanguageSetting, t, tn, type Key } from "./i18n";
import { getTheme, setTheme, type Theme } from "./theme";
import { CHECK_NOW, inDesktopApp, updates } from "./desktop";

const BIB_FIELDS: [string, Key][] = [["pages", "settings.field.pages"], ["volume", "settings.field.volume"], ["doi", "settings.field.doi"], ["url", "settings.field.url"],
  ["series", "settings.field.series"], ["publisher", "settings.field.publisher"], ["editor", "settings.field.editor"], ["isbn", "settings.field.isbn"]];

const TERMS: [string, Key][] = [["natural", "settings.terms.natural"], ["english", "settings.terms.english"]];
const THEMES: [Theme, Key][] = [["system", "settings.theme.system"], ["light", "settings.theme.light"], ["dark", "settings.theme.dark"]];
// Fixed release file names (release.yml), so this link always gives the newest extension.
const EXTENSION_ZIP = "https://github.com/jaein4722/snowlit/releases/latest/download/snowlit-extension.zip";
const LANGS: [string, Key][] = [["auto", "settings.language.auto"], ["ko", "settings.language.ko"], ["en", "settings.language.en"]];

/** `initial`: the part to show first, by its element id without "set-" ("decision"; the AI settings when the
 *  part isn't on this screen). */
export default function Settings({ onClose, initial }: { onClose: () => void; initial?: string }) {
  const [s, setS] = useState<any>(null);
  const [server, setServer] = useState(conn.server);
  const [token, setToken] = useState(conn.token);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [theme, setThemeState] = useState<Theme>(getTheme);
  const [upd, setUpd] = useState("");
  const [version, setVersion] = useState("");
  const checkNow = async () => {
    setUpd("…");
    try {
      const u = await updates.check();
      setVersion(u.current);
      if (!u.available) setUpd(t("settings.updateLatest"));
      else {
        setUpd(t(u.can_install ? "settings.updateFound" : "settings.updateFoundManual", { version: u.version || "" }));
        dispatchEvent(new Event(CHECK_NOW));
      }
    } catch (e: any) { setUpd(t("settings.updateError", { message: String(e?.message || e) })); }
  };

  useEffect(() => { api.settings().then(setS).catch((e) => setErr(t("settings.connectError", { message: e.message }))); }, []);
  useEffect(() => {  // opened for one part: show it and put the keyboard there
    if (!s || !initial) return;
    const el = document.getElementById("set-" + initial) || document.getElementById("set-ai");
    el?.scrollIntoView({ block: "start" });
    el?.focus({ preventScroll: true });
  }, [!!s, initial]);
  useEffect(() => {  // Esc closes the dialog, as any dialog
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [onClose]);

  const set = (path: string[], v: any) => setS((old: any) => {
    const n = structuredClone(old);
    let o = n;
    path.slice(0, -1).forEach((k) => { o[k] = o[k] ?? {}; o = o[k]; });
    o[path[path.length - 1]] = v;
    return n;
  });
  const save = async () => {
    setErr(""); setMsg("");
    const changedConn = server !== conn.server || token !== conn.token;
    conn.server = server; conn.token = token;
    if (changedConn) { location.reload(); return; }
    const newTok: string = s.server?.token || "";
    try {
      const saved = await api.saveSettings(s);
      setS(saved);
      if (applyLanguageSetting(saved.ui_language)) { location.reload(); return; }  // redraw everything in the new language
      if (newTok && !newTok.startsWith("••••") && newTok !== conn.token) { conn.token = newTok; setToken(newTok); }
      setMsg(t("settings.saved"));
    } catch (e: any) { setErr(e.message); }
  };
  const presetDesc = s && PRESETS.find((p) => p[0] === (s.bib_preset || "standard"))?.[2];

  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal">
        <div className="row between"><h2>{t("common.settings")}</h2><button className="ghost" onClick={onClose}>✕</button></div>

        {err && <div className="notice warn">{err}</div>}
        {s && <>
          <AISettings s={s} setS={setS} />

          <h3>{t("settings.language")}</h3>
          <div className="seg">
            {LANGS.map(([v, l]) => <button key={v} className={(s.ui_language || "auto") === v ? "on" : ""}
              onClick={() => set(["ui_language"], v)}>{t(l)}</button>)}
          </div>

          <h3>{t("settings.theme")}</h3>
          <div className="seg">
            {THEMES.map(([v, l]) => <button key={v} className={theme === v ? "on" : ""}
              onClick={() => { setTheme(v); setThemeState(v); }}>{t(l)}</button>)}
          </div>

          {inDesktopApp && <>
            <h3>{t("settings.updates")}</h3>
            <label className="check"><input type="checkbox" checked={s.update_check !== false} onChange={(e) => set(["update_check"], e.target.checked)} /> {t("settings.updateCheck")}</label>
            <div className="row">
              <button className="ghost" onClick={checkNow}>{t("settings.updateNow")}</button>
              {version && <small className="muted">{t("settings.updateCurrent", { version })}</small>}
              {upd && <small className="muted">{upd}</small>}
            </div>
          </>}

          <h3>{t("settings.extension")}</h3>
          <p className="hint">{t("settings.extensionIntro")}</p>
          <ol className="hint steps">
            <li>{tn("settings.extensionStep1", { download: <a href={EXTENSION_ZIP} target="_blank" rel="noreferrer">{t("settings.extensionDownload")}</a> })}</li>
            <li>{tn("settings.extensionStep2", { url: <code>chrome://extensions</code> })}</li>
            <li>{t("settings.extensionStep3")}</li>
          </ol>
          <p className="hint">{t("settings.extensionNote")}</p>

          <h3>{t("settings.library")}</h3>
          <label>{t("settings.libraryDir")} <small>{t("settings.libraryDirHint")}</small>
            <input value={s.library_dir} onChange={(e) => set(["library_dir"], e.target.value)} /></label>
          <div className="grid2">
            <label>{t("settings.translateTo")}<input value={s.translate_to} placeholder={t("settings.sameAsUi")} onChange={(e) => set(["translate_to"], e.target.value)} /></label>
            <label>{t("settings.answerLanguage")}<input value={s.answer_language} placeholder={t("settings.sameAsUi")} onChange={(e) => set(["answer_language"], e.target.value)} /></label>
          </div>
          <div className="bibfields"><small className="muted">{t("settings.termsTitle")} <span>{t("settings.termsHint")}</span></small>
            <div className="seg">
              {TERMS.map(([k, l]) => <button key={k} className={(s.translate_terms || "natural") === k ? "on" : ""} onClick={() => set(["translate_terms"], k)}>{t(l)}</button>)}
            </div>
            <label>{t("settings.glossary")} <small>{t("settings.glossaryHint")}</small>
              <textarea rows={3} value={(s.translate_glossary || []).join("\n")} placeholder={t("settings.glossaryPlaceholder")}
                onChange={(e) => set(["translate_glossary"], e.target.value.split("\n").map((x) => x.trim()).filter(Boolean))} /></label>
          </div>
          <div className="bibfields"><small className="muted">{t("settings.bibFormat")} <span>{t("settings.bibFormatHint")}</span></small>
            <div className="seg">
              {PRESETS.map(([k, l, d]) => <button key={k} title={t(d)} className={(s.bib_preset || "standard") === k ? "on" : ""} onClick={() => set(["bib_preset"], k)}>{l}</button>)}
            </div>
            <small className="muted">{presetDesc && t(presetDesc)}</small>
            {s.bib_preset === "custom" && <div className="row wrap">
              {BIB_FIELDS.map(([k, l]) => <label key={k} className="check"><input type="checkbox" checked={(s.bib_fields ?? []).includes(k)}
                onChange={(e) => set(["bib_fields"], e.target.checked ? [...(s.bib_fields ?? []), k] : (s.bib_fields ?? []).filter((x: string) => x !== k))} /> {t(l)}</label>)}
            </div>}
            <label className="check"><input type="checkbox" checked={(s.bib_unicode || "latex") === "latex"} onChange={(e) => set(["bib_unicode"], e.target.checked ? "latex" : "utf8")} /> {t("settings.bibUnicode")}</label>
            <small className="muted">{t("settings.bibVenue")}</small>
            <div className="seg">
              {VENUES.map(([k, l]) => <button key={k} className={(s.bib_venue || "dblp") === k ? "on" : ""} onClick={() => set(["bib_venue"], k)}>{t(l)}</button>)}
            </div>
            <small className="muted">{t(VENUES.find(([k]) => k === (s.bib_venue || "dblp"))![2])} {t("settings.bibVenueNote")}</small>
            <small className="muted">{t("settings.bibAuthors")}</small>
            <div className="seg">
              {AUTHORS.map(([k, l]) => <button key={k} className={(s.bib_authors || "first_last") === k ? "on" : ""} onClick={() => set(["bib_authors"], k)}>{t(l)}</button>)}
            </div>
            <small className="muted">{t("settings.bibAuthorsNote")}</small>
            <small className="muted">{t("settings.bibArxiv")}</small>
            <div className="seg">
              {ARXIV.map(([k, l]) => <button key={k} className={(s.bib_arxiv || "none") === k ? "on" : ""} onClick={() => set(["bib_arxiv"], k)}>{t(l)}</button>)}
            </div>
            <small className="muted">{t("settings.bibArxivNote")}</small>
          </div>
        </>}

        <details className="advanced" open={!s}>
          <summary>{t("settings.advanced")}</summary>
          <h3>{t("settings.connection")}</h3>
          <label>{t("settings.serverUrl")} <small>{t("settings.serverUrlHint")}</small>
            <input value={server} onChange={(e) => setServer(e.target.value)} placeholder={t("settings.serverUrlPlaceholder")} /></label>
          <label>{t("settings.token")} <small>{t("settings.tokenHint")}</small>
            <input value={token} onChange={(e) => setToken(e.target.value)} type="password" /></label>
          {s && <>
            <div className="grid2">
              <label>{t("settings.citekey")} <small>{"{auth} {year} {title} {Title}"}</small>
                <input value={s.citekey_pattern} onChange={(e) => set(["citekey_pattern"], e.target.value)} /></label>
              <label className="check"><input type="checkbox" checked={s.protect_title} onChange={(e) => set(["protect_title"], e.target.checked)} /> {t("settings.protectTitle")}</label>
            </div>

            <h3>{t("settings.serverToken")}</h3>
            <label>{t("common.token")} <small>{t("settings.serverTokenHint")}</small>
              <input type="password" value={s.server.token} onChange={(e) => set(["server", "token"], e.target.value)} /></label>
          </>}
        </details>
        <div className="row end">
          {msg && <span className="ok">{msg}</span>}
          <button className="ghost" onClick={onClose}>{t("common.close")}</button>
          <button onClick={save}>{t("common.save")}</button>
        </div>
      </div>
    </div>
  );
}

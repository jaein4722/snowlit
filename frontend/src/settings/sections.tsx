import { useState } from "react";
import { conn } from "../api";
import { PRESETS } from "../BibPanel";
import { CHECK_NOW, inDesktopApp, updates } from "../desktop";
import { t, tn, type Key } from "../i18n";
import { getTheme, setTheme, type Theme } from "../theme";
import { Check, Fold, Row, Seg } from "./ui";

/** What every section gets: the settings and a setter for one value at a path. */
export type SectionProps = { s: any; set: (path: string[], v: any) => void };

const LANGS: [string, Key][] = [["auto", "settings.language.auto"], ["ko", "settings.language.ko"], ["en", "settings.language.en"]];
const THEMES: [Theme, Key][] = [["system", "settings.theme.system"], ["light", "settings.theme.light"], ["dark", "settings.theme.dark"]];
const TERMS: [string, Key][] = [["natural", "settings.terms.natural"], ["english", "settings.terms.english"]];
// House style (docs/CITATION_ENGINE.md): how the venue and the authors are written. [value, label, example]
const VENUES: [string, Key, Key][] = [
  ["dblp", "settings.bibVenueDblp", "settings.bibVenueDblpEx"],
  ["full", "settings.bibVenueFull", "settings.bibVenueFullEx"],
  ["short", "settings.bibVenueShort", "settings.bibVenueShortEx"],
];
const AUTHORS: [string, Key][] = [["first_last", "settings.bibAuthorsFirstLast"], ["last_first", "settings.bibAuthorsLastFirst"]];
const ARXIV: [string, Key][] = [["none", "settings.bibArxivNone"], ["eprint", "settings.bibArxivEprint"], ["note", "settings.bibArxivNoteField"]];
const BIB_FIELDS: [string, Key][] = [["pages", "settings.field.pages"], ["volume", "settings.field.volume"], ["doi", "settings.field.doi"], ["url", "settings.field.url"],
  ["series", "settings.field.series"], ["publisher", "settings.field.publisher"], ["editor", "settings.field.editor"], ["isbn", "settings.field.isbn"]];
// Fixed release file names (release.yml), so this link always gives the newest extension.
const EXTENSION_ZIP = "https://github.com/jaein4722/snowlit/releases/latest/download/snowlit-extension.zip";

const opts = (xs: [string, Key, ...unknown[]][]): [string, string][] => xs.map(([k, l]) => [k, t(l)]);

// ------------------------------------------------------------ General
export function General({ s, set }: SectionProps) {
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
  return <>
    <Row id="ui_language" label={t("settings.language")} desc={t("settings.languageDesc")}>
      <Seg label={t("settings.language")} value={s.ui_language || "auto"} options={opts(LANGS)} onChange={(v) => set(["ui_language"], v)} />
    </Row>
    <Row id="theme" label={t("settings.theme")} desc={t("settings.themeDesc")}>
      <Seg label={t("settings.theme")} value={theme} options={opts(THEMES) as [Theme, string][]}
        onChange={(v) => { setTheme(v); setThemeState(v); }} />
    </Row>
    {inDesktopApp && <>
      <Row id="update_check" label={t("settings.updateCheck")} desc={t("settings.updateCheckDesc")}>
        <Check label={t("settings.updateCheck")} checked={s.update_check !== false} onChange={(v) => set(["update_check"], v)} />
      </Row>
      <Row id="update_now" label={t("settings.version")}
        desc={[version && t("settings.updateCurrent", { version }), upd].filter(Boolean).join(" · ") || undefined}>
        <button className="ghost" onClick={checkNow}>{t("settings.updateNow")}</button>
      </Row>
    </>}
  </>;
}

// ------------------------------------------------------------ Library
export function LibrarySection({ s, set }: SectionProps) {
  return <Row id="library_dir" label={t("settings.libraryDir")} desc={t("settings.libraryDirHint")} wide>
    <input value={s.library_dir} aria-label={t("settings.libraryDir")} spellCheck={false}
      onChange={(e) => set(["library_dir"], e.target.value)} />
  </Row>;
}

// ------------------------------------------------------------ Reading
export function Reading({ s, set }: SectionProps) {
  return <>
    <Row id="answer_language" label={t("settings.answerLanguage")} desc={t("settings.answerLanguageDesc")}>
      <input value={s.answer_language} aria-label={t("settings.answerLanguage")} placeholder={t("settings.sameAsUi")}
        onChange={(e) => set(["answer_language"], e.target.value)} />
    </Row>
    <Row id="translate_to" label={t("settings.translateTo")} desc={t("settings.translateToDesc")}>
      <input value={s.translate_to} aria-label={t("settings.translateTo")} placeholder={t("settings.sameAsUi")}
        onChange={(e) => set(["translate_to"], e.target.value)} />
    </Row>
    <Row id="translate_terms" label={t("settings.termsTitle")} desc={t("settings.termsHint")} wide>
      <Seg label={t("settings.termsTitle")} value={s.translate_terms || "natural"} options={opts(TERMS)} onChange={(v) => set(["translate_terms"], v)} />
    </Row>
    <Row id="translate_glossary" label={t("settings.glossary")} desc={t("settings.glossaryHint")} wide>
      <Glossary value={s.translate_glossary || []} onChange={(v) => set(["translate_glossary"], v)} />
    </Row>
  </>;
}

/** The glossary as typed (blank lines kept on screen); its list goes into the settings on every keystroke, so
 *  saving on leave, Esc and closing work as for any text field. */
const glossaryLines = (x: string) => x.split("\n").map((l) => l.trim()).filter(Boolean);
function Glossary({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [text, setText] = useState(value.join("\n"));
  const shown = same(glossaryLines(text), value) ? text : value.join("\n");  // saved, put back or failed: show what holds
  return <textarea rows={4} aria-label={t("settings.glossary")} value={shown} placeholder={t("settings.glossaryPlaceholder")}
    onChange={(e) => { setText(e.target.value); onChange(glossaryLines(e.target.value)); }} />;
}
const same = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

// ------------------------------------------------------------ BibTeX
export function Bib({ s, set }: SectionProps) {
  const preset = s.bib_preset || "standard";
  const presetDesc = PRESETS.find((p) => p[0] === preset)?.[2];
  const venue = VENUES.find(([k]) => k === (s.bib_venue || "dblp"))!;
  const fields: string[] = s.bib_fields ?? [];
  return <>
    <Row id="bib_preset" label={t("settings.bibFormat")} desc={presetDesc && t(presetDesc)} note={t("settings.bibFormatHint")}
      search={PRESETS.map((p) => p[1]).join(" ")}>
      <Seg label={t("settings.bibFormat")} value={preset} options={PRESETS.map(([k, l, d]) => [k, l, t(d)])} onChange={(v) => set(["bib_preset"], v)} />
    </Row>
    {preset === "custom" && <Row id="bib_fields" label={t("settings.bibFields")} wide>
      <div className="set-checks">
        {BIB_FIELDS.map(([k, l]) => <label key={k} className="check"><input type="checkbox" checked={fields.includes(k)}
          onChange={(e) => set(["bib_fields"], e.target.checked ? [...fields, k] : fields.filter((x) => x !== k))} /> {t(l)}</label>)}
      </div>
    </Row>}
    <Row id="bib_venue" label={t("settings.bibVenue")} desc={t(venue[2])} note={t("settings.bibVenueNote")} wide>
      <Seg label={t("settings.bibVenue")} value={venue[0]} options={opts(VENUES)} onChange={(v) => set(["bib_venue"], v)} />
    </Row>
    <Row id="bib_authors" label={t("settings.bibAuthors")} desc={t("settings.bibAuthorsNote")}>
      <Seg label={t("settings.bibAuthors")} value={s.bib_authors || "first_last"} options={opts(AUTHORS)} onChange={(v) => set(["bib_authors"], v)} />
    </Row>
    <Row id="bib_arxiv" label={t("settings.bibArxiv")} desc={t("settings.bibArxivNote")}>
      <Seg label={t("settings.bibArxiv")} value={s.bib_arxiv || "none"} options={opts(ARXIV)} onChange={(v) => set(["bib_arxiv"], v)} />
    </Row>
    <Row id="bib_unicode" label={t("settings.bibUnicode")} desc={t("settings.bibUnicodeDesc")}>
      <Check label={t("settings.bibUnicode")} checked={(s.bib_unicode || "latex") === "latex"} onChange={(v) => set(["bib_unicode"], v ? "latex" : "utf8")} />
    </Row>
    <Fold id="bib-adv" label={t("settings.showAdvanced")}>
      <Row id="citekey_pattern" label={t("settings.citekey")} desc={t("settings.citekeyDesc")}>
        <input value={s.citekey_pattern} aria-label={t("settings.citekey")} spellCheck={false}
          onChange={(e) => set(["citekey_pattern"], e.target.value)} />
      </Row>
      <Row id="protect_title" label={t("settings.protectTitle")} desc={t("settings.protectTitleDesc")}>
        <Check label={t("settings.protectTitle")} checked={!!s.protect_title} onChange={(v) => set(["protect_title"], v)} />
      </Row>
    </Fold>
  </>;
}

// ------------------------------------------------------------ Browser extension
export function Extension() {
  return <>
    <Row id="ext-install" label={t("settings.extensionInstall")} desc={t("settings.extensionIntro")} wide>
      <ol className="steps">
        <li>{tn("settings.extensionStep1", { download: <a href={EXTENSION_ZIP} target="_blank" rel="noreferrer">{t("settings.extensionDownload")}</a> })}</li>
        <li>{tn("settings.extensionStep2", { url: <code>chrome://extensions</code> })}</li>
        <li>{t("settings.extensionStep3")}</li>
      </ol>
    </Row>
    <Row id="ext-update" label={t("settings.extensionUpdate")} desc={t("settings.extensionNote")} />
  </>;
}

// ------------------------------------------------------------ Connection (this browser, and the server's own token)
/** Where this page finds the server. Not a server setting: kept in this browser, and applied by reloading. */
/** Another computer's Snowlit server: its address and its token, applied together with "Connect" (this browser
 *  only; the page reloads onto that server). Nothing happens while either is being typed. */
function RemoteServer({ reload }: { reload: () => void }) {
  const [server, setServer] = useState(conn.server);
  const [token, setToken] = useState(conn.token);
  const dirty = server.trim().replace(/\/$/, "") !== conn.server || token.trim() !== conn.token;
  const connect = () => { if (!dirty) return; conn.server = server; conn.token = token; reload(); };
  const reset = () => { setServer(conn.server); setToken(conn.token); };
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") { e.preventDefault(); connect(); }
    if (e.key === "Escape" && dirty) { e.preventDefault(); reset(); }
  };
  return <Row id="conn-server" label={t("settings.remote")} desc={t("settings.remoteHint")} wide
    search={t("settings.serverUrl") + " " + t("settings.token")}>
    <div className="set-remote">
      <label>{t("settings.serverUrl")}
        <input value={server} placeholder={t("settings.serverUrlPlaceholder")} spellCheck={false}
          onChange={(e) => setServer(e.target.value)} onKeyDown={keys} /></label>
      <label>{t("settings.token")}
        <input value={token} type="password" spellCheck={false} autoComplete="off"
          onChange={(e) => setToken(e.target.value)} onKeyDown={keys} /></label>
      <div className="row">
        <button type="button" disabled={!dirty} onClick={connect}>{t("settings.connect")}</button>
        {dirty && <button type="button" className="link" onClick={reset}>{t("common.cancel")}</button>}
      </div>
    </div>
  </Row>;
}

export function Connection({ s, set, reload }: { s: any | null; set: SectionProps["set"]; reload: () => void }) {
  return <>
    <RemoteServer reload={reload} />
    {s && <Row id="server_token" label={t("settings.serverToken")} desc={t("settings.serverTokenHint")}>
      <input type="password" value={s.server?.token || ""} aria-label={t("settings.serverToken")} autoComplete="off"
        onChange={(e) => set(["server", "token"], e.target.value)} />
    </Row>}
  </>;
}

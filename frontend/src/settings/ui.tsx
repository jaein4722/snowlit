import { createContext, useContext, useId, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { t } from "../i18n";

/** What a row needs from the settings view: the search query and the save state of each row. */
export type RowState = { ok: boolean; text: string };
export type SettingsView = {
  query: string;            // lower-case search text, "" when not searching
  all: boolean;             // the section's own title matches: show all its rows
  status: Record<string, RowState>;
  folds: Record<string, boolean>;
  setFold: (id: string, open: boolean) => void;
};
export const ViewCtx = createContext<SettingsView>({ query: "", all: true, status: {}, folds: {}, setFold: () => {} });

const norm = (x: string) => x.toLowerCase();
const shown = (v: SettingsView, ...texts: (ReactNode | string | undefined)[]) =>
  !v.query || v.all || texts.some((x) => typeof x === "string" && norm(x).includes(v.query));

/** "Saved" for a moment, or why the change could not be saved, for the row (or connection) with this id. */
export function RowStatus({ id }: { id: string }) {
  const st = useContext(ViewCtx).status[id];
  if (!st) return null;
  return <span className={"set-status " + (st.ok ? "ok" : "err")} role="status">{st.text}</span>;
}

/** One setting: label and a one-line description on the left, the control on the right (or below it when wide).
 *  `bare` shows only the control (one that carries its own title); `lazy` leaves the control out of search results; `id` ties the row to its save state; `search` adds words the search should find besides label and description. */
export function Row({ id, label, desc, note, wide, bare, lazy, search, children }: {
  id: string; label: string; desc?: ReactNode; note?: ReactNode; wide?: boolean; bare?: boolean; lazy?: boolean; search?: string;
  children?: ReactNode;
}) {
  const v = useContext(ViewCtx);
  if (!shown(v, label, desc, note, search)) return null;
  if (lazy && v.query) children = undefined;  // a control that asks the server or runs programs waits until its section is opened
  if (bare) return <div className="set-row wide" data-row={id} aria-label={label}><div className="set-row-ctl">{children}</div></div>;
  const ids = { label: "set-l-" + id, desc: desc ? "set-d-" + id : undefined };
  return <div className={"set-row" + (wide ? " wide" : "")} data-row={id}>
    <div className="set-row-text">
      <div className="set-row-label"><span id={ids.label}>{label}</span><RowStatus id={id} /></div>
      {desc && <div className="set-row-desc" id={ids.desc}>{desc}</div>}
      {note && <div className="set-row-note">{note}</div>}
    </div>
    {children !== undefined && <div className="set-row-ctl"><RowIds.Provider value={ids}>{children}</RowIds.Provider></div>}
  </div>;
}

/** The ids of the row's label and description, so a control in it can name itself after them. */
const RowIds = createContext<{ label?: string; desc?: string }>({});

/** Advanced options of a section, folded away. Stays open while the dialog is open; open while searching. */
export function Fold({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  const v = useContext(ViewCtx);
  const open = !!v.query || !!v.folds[id];
  return <div className={"set-fold" + (open ? " open" : "")}>
    {!v.query && <button type="button" className="set-fold-head" aria-expanded={open} onClick={() => v.setFold(id, !open)}>
      {open ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} {label}</button>}
    {open && <div className="set-fold-body">{children}</div>}
  </div>;
}

/** A segmented control: one of a few values. Native radios (arrow keys move the choice, one Tab stop), drawn as
 *  segments; named after the row it is in (or `label`), described by the row's description. */
export function Seg<V extends string>({ value, options, onChange, label }: {
  value: V; options: [V, ReactNode, string?][]; onChange: (v: V) => void; label: string;
}) {
  const ids = useContext(RowIds);
  const name = useId();
  return <div className="seg" role="radiogroup" aria-labelledby={ids.label} aria-label={ids.label ? undefined : label}
    aria-describedby={ids.desc}>
    {options.map(([k, l, title]) => <label key={k} title={title} className={value === k ? "on" : ""}>
      <input type="radio" name={name} value={k} checked={value === k} onChange={() => onChange(k)} />{l}</label>)}
  </div>;
}

/** A switch-like checkbox whose label is the row's. */
export const Check = ({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) =>
  <input type="checkbox" className="set-check" aria-label={label} checked={checked} onChange={(e) => onChange(e.target.checked)} />;

/** Texts for the save state of a row. */
export const savedText = () => t("settings.savedRow");

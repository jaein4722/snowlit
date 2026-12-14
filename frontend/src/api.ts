// Thin API client. Server URL and token are per-browser settings (localStorage),
// so the same UI works for a local backend or a self-hosted one.
import { language, t } from "./i18n";

// The app was called Folio until 0.1.0: carry this browser's saved server, token, layout and reading
// positions over to the new key names once.
try {
  if (!localStorage.getItem("snowlit.migrated")) {
    const old = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i) || "").filter((k) => k.startsWith("folio."));
    for (const k of old)
      if (localStorage.getItem("snowlit." + k.slice(6)) === null) localStorage.setItem("snowlit." + k.slice(6), localStorage.getItem(k)!);
    localStorage.setItem("snowlit.migrated", "1");
  }
} catch { /* storage unavailable */ }

export type Folder = { id: string; name: string; parent: string | null };
export type PaperSummary = {
  id: string; title: string; authors: string[]; year: string; venue: string;
  arxiv_id: string; doi: string; id_title?: string; folders: string[]; tags: string[]; added_at: number; has_pdf: boolean;
  bib_status: "dblp" | "doi" | "arxiv" | "manual" | "unresolved"; bib_key: string;
  is_preprint: boolean; has_upgrade: boolean; has_candidate: boolean; imported?: boolean;
  venue_short?: string; trashed_at?: number;
  review?: ReviewSummary | null;
};
/** The decision API over a lookup (backend review.py): one state per paper, shared by the BibTeX panel and the
 *  library row. Only the API/model ("by") and a probability come from the model. */
export type ReviewState = "check" | "doubted" | "confirmed" | "kept" | "choose" | "picked" | "settled_by_id" | "unavailable";
export type ReviewSummary = { state: ReviewState; found_by: string; score?: number | null; candidates: number;
  lookup_error?: string | null };
export type ReviewCandidate = { key: string; title: string; venue: string; year: string; type?: string;
  score?: number | null; authors?: "agrees" | "differs" | "unchecked"; found_by?: string; why?: string; p?: number };
export type ReviewDecision = { by: string; answer: "yes" | "no" | "pick" | "none" | "failed"; at: number; p?: number;
  key?: string; lookup_error?: string; blocked?: string;
  detail?: string };  // a failed call's full message: only in the response to that action, never kept
export type Review = { state: ReviewState; at: number; ours?: Record<string, string>; found_by?: string;
  score?: number | null; authors?: string; about?: { key?: string; doi?: string; title?: string; venue?: string; year?: string };
  candidates?: ReviewCandidate[]; decision?: ReviewDecision; newer?: string; lookup_error?: string | null;
  failed?: string[] };  // the sources a lookup couldn't ask, by name ("DBLP")
export type DblpHit = { key: string; title: string; venue: string; year: string; score?: number; jev_p?: number; verified_by?: string };
/** What one source said about the published version, and when (bib.json `published.sources`). */
export type PublishedSource = { source: string; answer: "found" | "none" | "failed"; at: number; kind?: string; doi?: string;
  dblp_key?: string; text?: string; stage?: string; checked?: "agrees" | "disagrees" | "unchecked"; lookup_error?: string;
  verifier?: string; p?: number };
/** Is there a published version of this preprint? (roadmap 5) */
export type Published = { status: "confirmed" | "candidate" | "not_found" | "failed"; stage: "" | "vor" | "accepted";
  checked_at: number; sources: PublishedSource[];
  target: { dblp_key?: string; doi?: string; title?: string; venue?: string; year?: string; checked?: string;
    jev_p?: number; verified_by?: string } | null };
/** How the kept record was found (bib.json `match`): code facts only. Absent on older entries and pasted ones. */
export type MatchConsidered = { key: string; title: string; venue: string; year: string; type: string; preprint: boolean;
  found_by: string; score: number; authors: "agrees" | "differs" | "unchecked"; why: string; p?: number; verified_by?: string };
export type Match = { found_by: string; at: number; score?: number | null; authors?: "agrees" | "differs" | "unchecked";
  settled?: boolean | null; title_from?: string; verifier?: { by: string; p: number }; considered?: MatchConsidered[];
  chosen_by?: "model" };  // "model": the decision model chose it at the user's request (found_by "user")
export type Paper = Omit<PaperSummary, "bib_status" | "bib_key" | "is_preprint" | "has_upgrade" | "has_candidate"> & {
  abstract: string; url: string;
  bib: { raw: string; status: PaperSummary["bib_status"]; source_url: string; is_preprint: boolean;
         key?: string; candidate?: DblpHit | null; published?: Published | null; checked_at: number;
         generated?: boolean; record?: Record<string, any> | null; alternates?: DblpHit[]; match?: Match | null;
         review?: Review | null;
         lookup_error?: string | null; render_warnings?: string[];
         history?: { raw: string; status: string; source_url: string; replaced_at: number }[];
         key_history?: { from: string; to: string; at: number }[];
         // the user's corrections (kept apart from the fetched record) and other versions of the work
         overrides?: Record<string, { value: string | string[]; replaced: string | string[]; at: number; source_changed?: string | string[] }>;
         versions?: { status: string; source_url: string; record: Record<string, any>; at: number }[];
         // what the DOI's registration (Crossref) says differently from dblp; null when Crossref couldn't be asked
         source_diff?: { field: string; dblp: string; crossref: string }[] | null };
};
/** Who answered a stored AI result: the connection, and (from 0.3.0) the model and effort that actually answered. */
export type Answered = { provider?: string; model?: string; effort?: string };
export type AIText = Answered & { text: string; provider: string; at?: number };
/** A selection translation kept on the paper: shown as an underline in the text and in the translation panel. */
export type TranslationNote = AIText & { id: string; source: string; page: number | null };
/** A kept selection explanation: the quoted text, or a captured region by its rectangle (page fractions). */
export type Explanation = AIText & { id: string; kind: "text" | "region"; source: string; page: number | null;
  rect?: number[] | null };
/** One page's paragraphs (found by code) and, once translated, each paragraph's translation by block id. */
/** rect: the first box; rects: every box (a paragraph that runs on into the next column has two). */
export type ParaBlock = { id: string; text: string; rect: number[]; rects?: number[][]; fs?: number };
export type PageBlocks = Answered & { page: number; blocks: ParaBlock[]; items?: Record<string, string>; at?: number };
export type TranslationStatus = { total: number; done: number[]; file: string | null };
/** A display equation found from the PDF's fonts: rect = [x, y, w, h] as page fractions. */
export type EqRegion = { rect: number[]; number: string | null; text: string };
export type Highlight = { id: string; text: string; category: string; page: number; color?: string; note?: string; mine?: boolean };
export type ChatMsg = Answered & { role: "user" | "assistant"; content: string; routed?: string | null; has_image?: boolean };
export type Chat = { id: string; title: string; messages: ChatMsg[] };

const LS_SERVER = "snowlit.server";
const LS_TOKEN = "snowlit.token";

export const conn = {
  get server() { return (localStorage.getItem(LS_SERVER) || "").replace(/\/$/, ""); },
  set server(v: string) { localStorage.setItem(LS_SERVER, v.trim()); },
  get token() { return localStorage.getItem(LS_TOKEN) || ""; },
  set token(v: string) { localStorage.setItem(LS_TOKEN, v.trim()); },
};

function url(path: string) { return conn.server + path; }

export function withToken(path: string) {
  const u = url(path);
  return conn.token ? u + (u.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(conn.token) : u;
}

/** fetch, with "the server can't be reached" said in the user's language instead of "Failed to fetch". */
async function reach(input: string, init: RequestInit): Promise<Response> {
  try { return await fetch(input, init); }
  catch (e: any) {
    if (e?.name === "AbortError") throw e;  // the caller cancelled it: not a connection problem
    throw Object.assign(new Error(t("api.unreachable")), { status: 0 });
  }
}

/** Sent after the server took a settings change (decisions.ts asks for the verifier again). */
export const SETTINGS_SAVED = "snowlit:settings-saved";

/** The library's state as GET /api/health reports it, asked once per page load: "" when it can be written, else
 *  why it can only be read. Rejects like the request (App turns 401/403 into the token gate). */
let healthAsk: Promise<{ ok: boolean; library: string; version: string; read_only?: boolean; read_only_reason?: string }> | null = null;
export const libraryHealth = () => (healthAsk = healthAsk || api.health());
export const readOnlyReason = (h: { read_only?: boolean; read_only_reason?: string } | null) =>
  h?.read_only ? h.read_only_reason || " " : "";

async function req<T>(method: string, path: string, body?: unknown, raw = false): Promise<T> {
  const headers: Record<string, string> = { "x-snowlit-lang": language() };  // server messages in the UI's language
  if (conn.token) headers["x-snowlit-token"] = conn.token;
  let b: BodyInit | undefined;
  if (body instanceof FormData) b = body;
  else if (body !== undefined) { headers["content-type"] = "application/json"; b = JSON.stringify(body); }
  const r = await reach(url(path), { method, headers, body: b });
  if (!r.ok) {
    let msg = `${r.status}`;
    try { const j = await r.json(); msg = j.detail || msg; } catch { /* ignore */ }
    throw Object.assign(new Error(msg), { status: r.status });
  }
  return (raw ? r.text() : r.json()) as Promise<T>;
}

export type ProviderStatus = { ready: boolean; note: string };
/** input/output are null when no call in the group reported tokens; `unknown` counts calls without a report. */
export type UsageSum = { calls: number; input: number | null; output: number | null; unknown: number; seconds: number;
  cost?: number | null };
export type UsagePeriod = { total: UsageSum; by_model: (UsageSum & { connection: string; kind: string; model: string | null })[];
  by_feature: (UsageSum & { feature: string })[] };
export type Usage = { months: { this_month: string; last_month: string }; file: string;
  this_month: UsagePeriod; last_month: UsagePeriod; all_time: UsagePeriod };
/** A model of a connection and the effort levels it takes ([] = no effort setting). */
export type ModelInfo = { id: string; label: string; efforts: string[]; default_effort: string };
export type ModelList = { models: ModelInfo[]; source: "seed" | "discovered" | "api" | "none"; error: string | null };
export type CliInfo = { kind: string; binary: string; installed: boolean; path: string; found_by: "path" | "folder" | "typed" | "";
  signed_in: boolean | null; install_url: string };
/** GET /api/decisions: the Decision APIs, where each takes its key from (never the key), the effective choices. */
export type DecisionInfo = {
  apis: { id: string; name: string; default_model: string; models: string[]; key_source: string }[];
  verify: { api: string; model?: string; threshold?: number; check_every?: boolean; choose_auto?: boolean }; route: { api: string; model?: string; light?: string; strong?: string };
};
export type AICatalog = {
  kinds: Record<string, { effort: boolean; efforts: string[]; cli: { binary: string; install_url: string } | null }>;
  templates: { name: string; conf: Record<string, any> }[];
};
export type RefEntry = { i: number; page: number; rect: number[]; text: string; number: number | null;
                         marker: { number?: number; surname?: string; year?: string } | null };
export type RefLookup = { i: number; entry: RefEntry; found: boolean; title_guess: string | null;
                          ids: { arxiv: string | null; doi: string | null }; notes: string[]; in_library: string | null;
                          record?: Record<string, any>; status?: string; is_preprint?: boolean; source_url?: string;
                          bibtex?: string; candidate?: DblpHit | null };
/** Server-wide ChatGPT sign-in. `logged_in` = signed in with ChatGPT plan usage granted;
 *  `signed_in` without it = the user declined plan usage. `pending` is set while a sign-in is in progress. */
export type ChatGPTAuth = {
  logged_in: boolean; signed_in: boolean; email: string; registered: boolean; welcome: boolean; usage_url: string;
  revoked?: boolean | null;
  pending: null | { mode: "browser"; auth_url?: string; error?: string | null };
};

export type StreamHandlers ={ onDelta?: (text: string, full: string) => void; onStatus?: (text: string) => void;
  /** status events of long jobs carry how far they are (n of total) */
  onProgress?: (ev: { text: string; n?: number; total?: number }) => void;
  /** cancels the request; the server then stops the AI call (the promise rejects with an AbortError) */
  signal?: AbortSignal };

/** .bib import (roadmap 14): what each entry of the user's file would become. */
export type ImportAction = "add" | "paste" | "file" | "rename" | "skip";
export type PaperRef = { id: string; key: string; title: string; year: string; by?: string; score?: number };
export type ImportRow = {
  i: number; kind: "new" | "in_library" | "parent" | "unreadable"; key: string; raw: string;
  type?: string; title?: string; authors?: string[]; year?: string; doi?: string; arxiv_id?: string;
  problems: string[]; notes?: string[]; invalid?: string; undefined?: string[]; dup_of?: number;
  found?: "resolved" | "review" | "rejected" | "not_found" | "failed" | null; conflict?: "doi" | "arxiv_id" | "authors"; source?: string; is_preprint?: boolean;
  source_url?: string; rendered?: string; record?: { title: string; year: string; booktitle?: string; journal?: string; authors: string[] };
  library?: PaperRef; key_state?: "same" | "other"; similar?: PaperRef; key_owner?: PaperRef;
  actions: ImportAction[]; action: ImportAction;
};
export type ImportPlan = { id: string; name: string; rows: ImportRow[]; preambles: number; comments: number; strings: number;
  summary: { total: number; resolved: number; unresolved: number; same_key: number; other_key: number; conflicts: number; unreadable: number } };
export type CitedKeys = { missing: number; other_key: number;
  keys: { key: string; state: "ok" | "missing" | "other_key"; paper?: PaperRef }[] };
export type ImportResult = {
  added: { i: number; id: string; key: string }[]; pasted: { i: number; id: string; key: string }[];
  filed: { i: number; id: string }[]; renamed: { i: number; id: string; from: string; to: string }[]; skipped: number[];
  failed: { i: number; key: string; message: string }[];
  key_report: { i: number; key: string; library_key: string; id: string; title: string }[];
  pdfs: { fetched: number; failed: { id: string; arxiv_id: string; message: string }[];
    skipped: { id: string; arxiv_id: string; message: string }[] };
};

/** POST and read an NDJSON event stream: {"t":"delta"|"status"|"done"|"error"}. Resolves with the done result. */
async function stream<T>(path: string, body: unknown, h: StreamHandlers = {}): Promise<T> {
  const headers: Record<string, string> = { "content-type": "application/json", "x-snowlit-lang": language() };
  if (conn.token) headers["x-snowlit-token"] = conn.token;
  const r = await reach(url(path), { method: "POST", headers, body: JSON.stringify(body ?? {}), signal: h.signal });
  if (!r.ok || !r.body) {
    let msg = `${r.status}`;
    try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
    throw Object.assign(new Error(msg), { status: r.status });
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "", full = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line) continue;
      const ev = JSON.parse(line);
      if (ev.t === "delta") { full += ev.text; h.onDelta?.(ev.text, full); }
      else if (ev.t === "status") { h.onStatus?.(ev.text); h.onProgress?.(ev); }
      else if (ev.t === "error") throw new Error(ev.message);
      else if (ev.t === "done") return ev.result as T;
    }
    if (done) break;
  }
  throw new Error(t("api.streamCut"));
}

export type BatchAction = "trash" | "restore" | "purge" | "add_folder" | "remove_folder";
/** skipped: papers gone meanwhile (trashed or deleted elsewhere); failed: papers that could not be changed. */
/** A restore that had to give a paper a new citation key (its old one is now another paper's). */
export type KeyRenamed = { from: string; to: string };
export type BatchResult = {
  ok: string[]; skipped: string[]; failed: { id: string; message: string }[];
  renamed?: (KeyRenamed & { id: string })[];
};
const exportPath = (folder: string | null, ids?: string[]) =>
  "/api/export.bib" + (ids ? `?ids=${ids.join(",")}` : folder ? `?folder=${folder}` : "");

export const api = {
  stream: <T = AIText>(id: string, kind: string, body: unknown, h: StreamHandlers, force = false) =>
    stream<T>(`/api/papers/${id}/stream/${kind}${force ? "?force=true" : ""}`, body, h),
  streamChat: (id: string, cid: string, message: string, opts: { images?: string[]; quote?: string; page?: number; use?: { connection: string; model: string } }, h: StreamHandlers) =>
    stream<Chat>(`/api/papers/${id}/chats/${cid}/stream`, { message, ...opts }, h),
  previewCommand: (conf: any) => req<{ command: string | null }>("POST", "/api/providers/preview", conf),
  testProvider: (conf: any) => req<{ ok: boolean; reply?: string; error?: string; seconds: number; first_token_seconds?: number | null }>("POST", "/api/providers/test", conf),
  providerStatus: (providers: Record<string, any>) => req<Record<string, ProviderStatus>>("POST", "/api/providers/status", { providers }),
  providerModels: (conf: any) => req<ModelList>("POST", "/api/providers/models", conf),
  aiCatalog: () => req<AICatalog>("GET", "/api/ai/catalog"),
  usage: () => req<Usage>("GET", "/api/usage"),
  decisions: () => req<DecisionInfo>("GET", "/api/decisions"),
  decisionModels: (apiId: string) => req<{ models: string[] }>("GET", `/api/decisions/models?api=${encodeURIComponent(apiId)}`),
  aiClis: (providers: Record<string, any>) => req<CliInfo[]>("POST", "/api/ai/clis", { providers }),
  chatgpt: () => req<ChatGPTAuth>("GET", "/api/auth/chatgpt"),
  chatgptLogin: (opts: { new_account?: boolean; consent?: boolean } = {}) => req<ChatGPTAuth & { auth_url: string }>("POST", "/api/auth/chatgpt/login", opts),
  chatgptComplete: (redirect_url: string) => req<ChatGPTAuth>("POST", "/api/auth/chatgpt/complete", { redirect_url }),
  chatgptModels: () => req<{ slug: string; display_name: string }[]>("GET", "/api/auth/chatgpt/models"),
  chatgptAck: () => req<ChatGPTAuth>("POST", "/api/auth/chatgpt/ack"),
  chatgptCancel: () => req<ChatGPTAuth>("POST", "/api/auth/chatgpt/cancel"),
  chatgptLogout: () => req<ChatGPTAuth>("POST", "/api/auth/chatgpt/logout"),
  health: () => req<{ ok: boolean; library: string; version: string; read_only?: boolean; read_only_reason?: string }>("GET", "/api/health"),
  folders: () => req<Folder[]>("GET", "/api/folders"),
  createFolder: (name: string, parent: string | null) => req<Folder>("POST", "/api/folders", { name, parent }),
  updateFolder: (id: string, patch: Partial<Folder>) => req<Folder>("PATCH", `/api/folders/${id}`, patch),
  deleteFolder: (id: string) => req("DELETE", `/api/folders/${id}`),
  papers: (p: { folder?: string | null; q?: string; unfiled?: boolean }) => {
    const s = new URLSearchParams();
    if (p.folder) s.set("folder", p.folder);
    if (p.q) s.set("q", p.q);
    if (p.unfiled) s.set("unfiled", "true");
    return req<PaperSummary[]>("GET", "/api/papers?" + s.toString());
  },
  paper: (id: string) => req<Paper>("GET", `/api/papers/${id}`),
  patchPaper: (id: string, patch: Partial<Paper>) => req<Paper>("PATCH", `/api/papers/${id}`, patch),
  deletePaper: (id: string) => req("DELETE", `/api/papers/${id}`),
  trash: () => req<PaperSummary[]>("GET", "/api/trash"),
  restorePaper: (id: string) => req<PaperSummary & { key_renamed?: KeyRenamed }>("POST", `/api/trash/${id}/restore`),
  purgePaper: (id: string) => req("DELETE", `/api/trash/${id}`),
  /** One action on several papers; papers that fail are listed and don't stop the rest. */
  batch: (action: BatchAction, ids: string[], folder?: string | null) =>
    req<BatchResult>("POST", "/api/papers/batch", { action, ids, folder: folder ?? null }),
  importQuery: (query: string, folder: string | null) => req<Paper & { duplicate?: boolean }>("POST", "/api/import", { query, folder }),
  upload: (file: File, folder: string | null) => {
    const fd = new FormData(); fd.append("file", file); if (folder) fd.append("folder", folder);
    return req<Paper & { duplicate?: boolean }>("POST", "/api/import/upload", fd);
  },
  attachPdf: (id: string, file: File) => { const fd = new FormData(); fd.append("file", file); return req<Paper>("POST", `/api/papers/${id}/pdf`, fd); },
  pdfUrl: (id: string) => withToken(`/api/papers/${id}/pdf`),
  /** the paper with its translated pages set in (built by the server from the cached translations) */
  translatedPdfUrl: (id: string, v: number) => withToken(`/api/papers/${id}/translated.pdf?v=${v}`),
  resolveBib: (id: string, fresh = false) => req<Paper>("POST", `/api/papers/${id}/bib/resolve${fresh ? "?fresh=true" : ""}`),
  putBib: (id: string, raw: string, use_raw_key: boolean) => req<Paper>("PUT", `/api/papers/${id}/bib`, { raw, use_raw_key }),
  putBibField: (id: string, field: string, value: string | null) => req<Paper>("PUT", `/api/papers/${id}/bib/field`, { field, value }),
  equations: (id: string) => req<{ pages: Record<string, EqRegion[]> }>("GET", `/api/papers/${id}/equations`),
  references: (id: string) => req<{ page?: number; style?: string; entries: RefEntry[] }>("GET", `/api/papers/${id}/references`),
  lookupReference: (id: string, i: number) => req<RefLookup>("POST", `/api/papers/${id}/references/${i}/lookup`),
  addReference: (id: string, i: number) => req<Paper & { duplicate?: boolean }>("POST", `/api/papers/${id}/references/${i}/add`),
  bibText: (id: string, preset?: string) => req<string>("GET", `/api/papers/${id}/bib.txt${preset ? `?preset=${preset}` : ""}`, undefined, true),
  renameKey: (id: string, key: string) => req<Paper>("PUT", `/api/papers/${id}/bib/key`, { key }),
  checkUpgrade: (id: string) => req<Paper>("POST", `/api/papers/${id}/bib/check-upgrade`),
  acceptPublished: (id: string) => req<Paper>("POST", `/api/papers/${id}/bib/accept-published`),
  acceptDblp: (id: string, key: string) => req<Paper>("POST", `/api/papers/${id}/bib/accept-dblp`, { key }),
  bibImportPreview: (text: string, name: string, h: StreamHandlers) => stream<ImportPlan>("/api/bib/import/preview", { text, name }, h),
  bibImportApply: (body: { id: string; choices: Record<number, { action: ImportAction; keep_key: boolean }>; keep_keys: boolean;
    folder: string | null; fetch_pdfs: boolean }, h: StreamHandlers) => stream<ImportResult>("/api/bib/import/apply", body, h),
  citedKeys: (text: string) => req<CitedKeys>("POST", "/api/bib/cited-keys", { text }),
  reviewCheck: (id: string) => req<Paper>("POST", `/api/papers/${id}/bib/review/check`),
  reviewKeep: (id: string) => req<Paper>("POST", `/api/papers/${id}/bib/review/keep`),
  reviewDecide: (id: string) => req<Paper>("POST", `/api/papers/${id}/bib/review/decide`),
  reviewUse: (id: string, key: string) => req<Paper>("POST", `/api/papers/${id}/bib/review/use`, { key }),
  reviewRevert: (id: string) => req<Paper>("POST", `/api/papers/${id}/bib/review/revert`),
  checkAllUpgrades: () => req<{ checked: number }>("POST", "/api/bib/check-upgrades"),
  exportUrl: (folder: string | null, ids?: string[]) => withToken(exportPath(folder, ids)),
  exportText: (folder: string | null, ids?: string[]) => req<string>("GET", exportPath(folder, ids), undefined, true),
  aiCached: (id: string) => req<{ summary3: AIText | null; summary: AIText | null; highlights: (Answered & { items: Highlight[] }) | null;
    translation_notes: { items: TranslationNote[] } | null; explanations: { items: Explanation[] } | null }>("GET", `/api/papers/${id}/ai`),
  blocks: (id: string, page: number) => req<PageBlocks>("GET", `/api/papers/${id}/blocks/${page}`),
  translationStatus: (id: string) => req<TranslationStatus>("GET", `/api/papers/${id}/translation`),
  exportTranslation: (id: string) => req<TranslationStatus>("POST", `/api/papers/${id}/translation/export`),
  deleteTranslationNote: (id: string, nid: string) => req("DELETE", `/api/papers/${id}/translation-notes/${nid}`),
  deleteExplanation: (id: string, eid: string) => req("DELETE", `/api/papers/${id}/explanations/${eid}`),
  ai: <T = AIText>(id: string, kind: string, body?: unknown, force = false) =>
    req<T>("POST", `/api/papers/${id}/ai/${kind}${force ? "?force=true" : ""}`, body ?? {}),
  annotations: (id: string) => req<{ items: Highlight[] }>("GET", `/api/papers/${id}/annotations`),
  saveAnnotations: (id: string, items: Highlight[]) => req("PUT", `/api/papers/${id}/annotations`, { items }),
  chats: (id: string) => req<Chat[]>("GET", `/api/papers/${id}/chats`),
  newChat: (id: string) => req<Chat>("POST", `/api/papers/${id}/chats`),
  deleteChat: (id: string, cid: string) => req("DELETE", `/api/papers/${id}/chats/${cid}`),
  sendChat: (id: string, cid: string, message: string, opts: { images?: string[]; quote?: string; page?: number } = {}) =>
    req<Chat>("POST", `/api/papers/${id}/chats/${cid}`, { message, ...opts }),
  settings: () => req<any>("GET", "/api/settings"),
  saveSettings: (s: any) => req<any>("PUT", "/api/settings", s).then((r) => { dispatchEvent(new Event(SETTINGS_SAVED)); return r; }),
};

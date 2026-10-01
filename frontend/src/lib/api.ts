// The API client. Every backend call in the app goes through this file.
//
// NEXT_PUBLIC_API_BASE selects the backend:
//   "mock"                  → in-browser fixtures (src/lib/mock/), 300 ms delay
//   "http://localhost:8000" → the FastAPI backend
//   unset                   → treated as "mock", with a one-time console warning
//
// Both modes go through the same `send()` and see the same HTTP semantics
// (status codes, Retry-After, {"detail": ...} errors), so switching the env
// var is the only change needed when the backend lands.

import { getToken, refreshSession, sessionEnded, tokenIsStale } from "./auth";
import { AUTH_MODE } from "./config";
import { LIMITS } from "./limits";
import type {
  ApplicationDetail,
  ApplicationSummary,
  AuthResponse,
  AdminUserDetail,
  AdminUserRow,
  BaseResume,
  FeedFilters,
  FeedSort,
  ResumeDoc,
  ResumeFileLink,
  ResumeFull,
  ResumeSummary,
  TailorResult,
  FeedStatus,
  IngestStatus,
  Me,
  Page,
  Posting,
  Presign,
  Profile,
  ProfileAccepted,
  ProfileInput,
  Resume,
  Review,
  AdminReviewPage,
  ReviewInput,
  Stats,
} from "./types";

const RAW_BASE = process.env.NEXT_PUBLIC_API_BASE;
const USE_MOCK = !RAW_BASE || RAW_BASE === "mock";
const BASE = USE_MOCK ? "" : RAW_BASE.replace(/\/+$/, "");

let warned = false;
function warnIfDefaulted() {
  if (!RAW_BASE && !warned && typeof window !== "undefined") {
    warned = true;
    console.warn(
      "[step1] NEXT_PUBLIC_API_BASE is not set, so the in-browser mock API is in use. " +
        "Set it to http://localhost:8000 to use the real backend."
    );
  }
}

export class ApiError extends Error {
  status: number;
  /** seconds, from a Retry-After header on the error, if there was one */
  retryAfter: number | null;
  constructor(status: number, detail: string, retryAfter: number | null = null) {
    super(detail);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

type Query = Record<string, string | number | boolean | undefined | null>;

interface SendOpts {
  query?: Query;
  body?: unknown;
  /** false for login/register: a 401 there is "wrong password", not a bounce. */
  authRedirect?: boolean;
  /** set on the one retry after the token was renewed */
  renewed?: boolean;
  /** a file comes back, not JSON: the body is a Blob */
  binary?: boolean;
}

interface RawResponse {
  status: number;
  headers: Headers;
  body: unknown;
}

function qs(query?: Query): string {
  if (!query) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

function detailOf(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string" && d) return d;
    // FastAPI validation errors: detail is a list of {msg, loc}
    if (Array.isArray(d) && d.length && typeof d[0]?.msg === "string") {
      return d.map((e: { msg: string }) => e.msg).join("; ");
    }
  }
  if (typeof body === "string" && body) return body;
  return `Request failed (${status})`;
}

async function send(method: string, path: string, opts: SendOpts = {}): Promise<RawResponse> {
  const { query, body, authRedirect = true } = opts;
  // Cognito mode: renew a token that is about to run out before using it.
  if (tokenIsStale()) await refreshSession();
  const token = getToken();
  let res: RawResponse;

  if (USE_MOCK) {
    warnIfDefaulted();
    const { handle } = await import("./mock");
    res = await handle(method, path + qs(query), body, token);
  } else {
    let r: Response;
    try {
      r = await fetch(`${BASE}${path}${qs(query)}`, {
        method,
        headers: {
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw new ApiError(0, "Can't reach the StEP1 API. Check your connection and try again.");
    }
    if (opts.binary && r.ok) {
      res = { status: r.status, headers: r.headers, body: await r.blob() };
      return res;
    }
    const text = await r.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = text;
      }
    }
    res = { status: r.status, headers: r.headers, body: parsed };
  }

  if (res.status === 401 && authRedirect && typeof window !== "undefined") {
    // Cognito mode: the token may simply have run out. Renew it and ask once
    // more; nobody needs to know.
    if (AUTH_MODE === "cognito" && !opts.renewed && token && (await refreshSession())) {
      return send(method, path, { ...opts, renewed: true });
    }
    sessionEnded();
    throw new ApiError(401, "Your session expired. Sign in again.");
  }
  if (res.status >= 400) {
    const after = Number(res.headers.get("Retry-After"));
    throw new ApiError(res.status, detailOf(res.body, res.status), Number.isFinite(after) && after > 0 ? after : null);
  }
  return res;
}

async function json<T>(method: string, path: string, opts?: SendOpts): Promise<T> {
  return (await send(method, path, opts)).body as T;
}

const enc = encodeURIComponent;

// ---------- auth ----------

export function register(email: string, password: string, display_name?: string) {
  return json<AuthResponse>("POST", "/auth/register", {
    body: { email, password, ...(display_name ? { display_name } : {}) },
    authRedirect: false,
  });
}

export function login(email: string, password: string) {
  return json<AuthResponse>("POST", "/auth/login", {
    body: { email, password },
    authRedirect: false,
  });
}

// ---------- reviews ----------

export function submitReview(input: ReviewInput) {
  return json<Review>("POST", "/reviews", { body: input });
}

/** Admins only. Anyone else gets a 404, as if the page didn't exist. */
export function getAdminReviews(page = 1, page_size = PAGE_SIZE) {
  return json<AdminReviewPage>("GET", "/admin/reviews", { query: { page, page_size } });
}

export function getMe() {
  return json<Me>("GET", "/me");
}

/** Deletes the account and everything in it. In local mode the API asks
 *  for the password again (403 means it was wrong, and its message says so).
 *  In cognito mode there is no password to ask for. */
export async function deleteAccount(password?: string): Promise<void> {
  await send("DELETE", "/me", password === undefined ? {} : { body: { password } });
}

// ---------- profile ----------

/** null when the profile has not been created yet (404). */
export async function getProfile(): Promise<Profile | null> {
  try {
    return await json<Profile>("GET", "/profile");
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

/** PUT /profile → 202. Returns the Retry-After poll hint in seconds. */
export async function putProfile(
  input: ProfileInput
): Promise<ProfileAccepted & { retryAfter: number }> {
  const res = await send("PUT", "/profile", { body: input });
  return { ...(res.body as ProfileAccepted), retryAfter: retryAfterOf(res.headers, 1) };
}

function retryAfterOf(h: Headers, fallback: number): number {
  const n = Number(h.get("Retry-After"));
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Checked before any request is made: PDF only, 1 KB to 5 MB.
 *  Returns what is wrong, or null. The server checks again, and also looks
 *  at the file's contents, which the browser can't be trusted to do. */
export function validateResume(file: File): string | null {
  const isPdf = /\.pdf$/i.test(file.name) && (file.type === "application/pdf" || file.type === "");
  if (!isPdf) return "Resumes must be PDF files. Export your resume as a PDF and try again.";
  if (file.size < LIMITS.resumeMinBytes) {
    return `That file is only ${fileSize(file.size)}, which is too small to be a resume. It needs to be at least 1 KB.`;
  }
  if (file.size > LIMITS.resumeMaxBytes) {
    return `That file is ${fileSize(file.size)}. Resumes can be at most 5 MB.`;
  }
  return null;
}

/** presign → PUT the bytes → commit. Returns the parsed resume. */
export async function uploadResume(file: File): Promise<Resume> {
  const err = validateResume(file);
  if (err) throw new ApiError(422, err);
  const presign = await json<Presign>("POST", "/profile/resume/presign", {
    body: { filename: file.name, content_type: "application/pdf", size: file.size },
  });
  await putUpload(presign, file);
  return json<Resume>("POST", "/profile/resume/commit", {
    body: { key: presign.key, filename: file.name },
  });
}

/** The one place that PUTs file bytes to the upload URL.
 *
 *  The headers the API returned are sent exactly as given: a presigned URL
 *  signs them, and a changed or extra header breaks the signature. The only
 *  thing ever added is our own bearer token, and only when the URL is our
 *  own API (local storage mode), which needs it like any other route. A
 *  presigned S3 URL carries its own signature and is sent nothing extra. */
async function putUpload(p: Presign, file: File): Promise<void> {
  const token = getToken();
  const presigned = /[?&](X-Amz-Signature|Signature)=/i.test(p.upload_url);
  const headers: Record<string, string> = {
    ...p.headers,
    ...(token && !presigned ? { Authorization: `Bearer ${token}` } : {}),
  };
  if (USE_MOCK) {
    const { handleUpload } = await import("./mock");
    await handleUpload(p.upload_url, file);
    return;
  }
  let r: Response;
  try {
    r = await fetch(p.upload_url, { method: p.method || "PUT", headers, body: file });
  } catch {
    throw new ApiError(0, "Upload failed. Check your connection and try again.");
  }
  if (!r.ok) {
    let body: unknown = null;
    try {
      body = await r.json();
    } catch {
      // non-JSON (S3 returns XML)
    }
    throw new ApiError(r.status, detailOf(body, r.status));
  }
}

// ---------- feed ----------

export const PAGE_SIZE = 20;

function feedQuery(f: Partial<FeedFilters>, page: number, page_size: number, sort: FeedSort): Query {
  return {
    page,
    page_size,
    // Always sent, so the order on screen never depends on the server default.
    sort,
    roles: f.roles?.length ? f.roles.join(",") : undefined,
    location: f.location || undefined,
    term: f.term || undefined,
    min_score: f.min_score ?? undefined,
    remote: f.remote ? "true" : undefined,
    kind: f.kind || undefined,
  };
}

export function getFeed(
  f: Partial<FeedFilters>,
  page = 1,
  page_size = PAGE_SIZE,
  sort: FeedSort = "recent"
) {
  return json<Page<Posting>>("GET", "/feed", { query: feedQuery(f, page, page_size, sort) });
}

export async function getFeedStatus(): Promise<FeedStatus & { retryAfter: number | null }> {
  const res = await send("GET", "/feed/status");
  const h = res.headers.get("Retry-After");
  return { ...(res.body as FeedStatus), retryAfter: h ? retryAfterOf(res.headers, 1) : null };
}

/** Public numbers for the About page. No account needed, and a failure here
 *  never redirects anyone. */
export function getStats() {
  return json<Stats>("GET", "/stats", { authRedirect: false });
}

/** How fresh the listings are. This only feeds one informational line, so a
 *  401 here never signs the user out — the feed call decides that. Callers
 *  treat any failure (an older backend without the route, the network) as
 *  "nothing to show". */
export function getIngestStatus() {
  return json<IngestStatus>("GET", "/ingest/status", { authRedirect: false });
}

export function getPosting(id: string) {
  return json<Posting>("GET", `/postings/${enc(id)}`);
}

// ---------- saved ----------

export function getSaved(page = 1, page_size = PAGE_SIZE) {
  return json<Page<Posting>>("GET", "/saved", { query: { page, page_size } });
}

export async function savePosting(id: string): Promise<void> {
  await send("POST", `/saved/${enc(id)}`);
}

export async function unsavePosting(id: string): Promise<void> {
  await send("DELETE", `/saved/${enc(id)}`);
}

// ---------- applications ----------

export async function getApplications(): Promise<ApplicationSummary[]> {
  return (await json<{ items: ApplicationSummary[] }>("GET", "/applications")).items;
}

export function createApplication(posting_id: string, applied_at?: string) {
  return json<ApplicationDetail>("POST", "/applications", {
    body: { posting_id, ...(applied_at ? { applied_at } : {}) },
  });
}

export function getApplication(id: number | string) {
  return json<ApplicationDetail>("GET", `/applications/${enc(String(id))}`);
}

export function addEvent(
  id: number | string,
  ev: { kind: string; occurred_at?: string; note?: string }
) {
  return json<ApplicationDetail>("POST", `/applications/${enc(String(id))}/events`, {
    body: ev,
  });
}

// ---------- admin: people ----------

export function getAdminUsers(q: string, page = 1, page_size = PAGE_SIZE) {
  return json<Page<AdminUserRow>>("GET", "/admin/users", { query: { q: q.trim() || undefined, page, page_size } });
}

export function getAdminUser(id: number | string) {
  return json<AdminUserDetail>("GET", `/admin/users/${enc(String(id))}`);
}

/** A short-lived link to the person's uploaded resume. 404 if they have none. */
export function getAdminUserResumeFile(id: number | string) {
  return json<ResumeFileLink>("GET", `/admin/users/${enc(String(id))}/resume-file`);
}

// ---------- resumes ----------

/** Every entry with both lists present, whatever an older record left out. */
export function withLists<T extends ResumeDoc>(doc: T): T {
  return {
    ...doc,
    sections: (doc.sections ?? []).map((s) => ({
      ...s,
      entries: (s.entries ?? []).map((e) => ({ ...e, lines: e.lines ?? [], bullets: e.bullets ?? [] })),
    })),
  };
}

const full = async (p: Promise<ResumeFull>) => {
  const r = await p;
  return { ...r, doc: withLists(r.doc) };
};

/** A first draft of the base resume, read from the uploaded file. */
export async function extractBaseResume() {
  return withLists(await json<BaseResume>("POST", "/resume/base/extract"));
}

/** null when there is no base resume yet (404). */
export async function getBaseResume(): Promise<BaseResume | null> {
  try {
    return withLists(await json<BaseResume>("GET", "/resume/base"));
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

export async function saveBaseResume(base: BaseResume) {
  return withLists(await json<BaseResume>("PUT", "/resume/base", { body: base }));
}

/** Exactly one of posting_id and job_text. Takes 10 to 40 seconds. */
export async function tailorResume(input: { posting_id: string } | { job_text: string }) {
  const r = await json<TailorResult>("POST", "/tailor", { body: input });
  return { ...r, draft: withLists(r.draft) };
}

export function createResume(input: { name: string; doc: ResumeDoc; posting_id?: string }) {
  return full(json<ResumeFull>("POST", "/resumes", { body: input }));
}

export async function listResumes(): Promise<ResumeSummary[]> {
  return (await json<{ items: ResumeSummary[] }>("GET", "/resumes")).items;
}

export function getResume(id: number | string) {
  return full(json<ResumeFull>("GET", `/resumes/${enc(String(id))}`));
}

export function updateResume(id: number | string, change: { name?: string; doc?: ResumeDoc }) {
  return full(json<ResumeFull>("PUT", `/resumes/${enc(String(id))}`, { body: change }));
}

export async function deleteResume(id: number | string): Promise<void> {
  await send("DELETE", `/resumes/${enc(String(id))}`);
}

export type ResumeFormat = "pdf" | "docx";

/** The file name the server gave, from Content-Disposition. The API must
 *  list that header in Access-Control-Expose-Headers for a browser to read
 *  it across origins; without it the fallback name is used. */
export function filenameFrom(header: string | null, fallback: string): string {
  if (header) {
    const star = header.match(/filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/);
    if (star) {
      try {
        return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""));
      } catch {
        // fall through to the plain form
      }
    }
    const plain = header.match(/filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;]+)/);
    const name = plain?.[1] ?? plain?.[2]?.trim();
    if (name) return name;
  }
  return fallback;
}

/** A rendered PDF to look at, and how many pages it came to (from
 *  X-Resume-Pages, which the API exposes to the browser; null if absent). */
export interface ResumePreview {
  blob: Blob;
  pages: number | null;
}

function previewOf(res: RawResponse): ResumePreview {
  const n = Number.parseInt(res.headers.get("X-Resume-Pages") ?? "", 10);
  return { blob: res.body as Blob, pages: Number.isFinite(n) && n > 0 ? n : null };
}

/** The PDF of a resume that isn't saved (or has unsaved changes). */
export async function previewResume(doc: ResumeDoc): Promise<ResumePreview> {
  const { name, contact, sections } = doc; // just the resume: no skill list
  return previewOf(await send("POST", "/resume/preview", { body: { doc: { name, contact, sections } }, binary: true }));
}

/** The PDF of a saved resume, as saved. */
export async function previewSavedResume(id: number | string): Promise<ResumePreview> {
  return previewOf(await send("GET", `/resumes/${enc(String(id))}/preview`, { binary: true }));
}

/** Fetches the rendered resume (with the bearer header) and returns it with
 *  the server's file name. */
export async function downloadResume(
  id: number | string,
  format: ResumeFormat,
  fallbackName: string
): Promise<{ blob: Blob; filename: string }> {
  const res = await send("GET", `/resumes/${enc(String(id))}/download`, { query: { format }, binary: true });
  const fallback = `${fallbackName.replace(/[^\w .-]+/g, "").trim() || "resume"}.${format}`;
  return { blob: res.body as Blob, filename: filenameFrom(res.headers.get("Content-Disposition"), fallback) };
}

/** Hands a file to the browser to save. */
export function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

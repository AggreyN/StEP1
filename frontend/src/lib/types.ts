// Hand-written types for the StEP1 API contract (FRONTEND_BRIEF.md "Shared
// response shapes" + the agreed endpoint list). Field names here must match
// the backend exactly — do not add fields the contract doesn't carry.

export type RoleKey =
  | "software"
  | "ai_ml_data"
  | "data_analytics"
  | "hardware"
  | "quant"
  | "product_management"
  | "program_management"
  | "solutions_architecture"
  | "security"
  | "infra_devops"
  | "design_ux"
  | "it_support"
  | "tech_consulting"
  | "research"
  | "ib_mna"
  | "private_capital"
  | "equity_research"
  | "asset_wealth_mgmt"
  | "actuarial_insurance"
  | "real_estate"
  | "accounting_audit_tax"
  | "corporate_finance_fpa"
  | "risk_analytics"
  | "business_systems"
  | "supply_chain_ops"
  | "human_resources"
  | "marketing_brand"
  | "sales_bizdev"
  | "consulting_strategy";

/** The two feeds. A posting can sit in both. */
export type Vertical = "tech" | "business";

export interface User {
  id: number | string;
  email: string;
  display_name: string | null;
}

export interface Me extends User {
  onboarded: boolean;
  /** The site's owner. Only admins may open /admin. */
  is_admin: boolean;
}

/** POST /reviews body. */
export interface ReviewInput {
  rating: number; // 1 to 5
  body: string; // trimmed, 1 to 2000 characters
}

/** POST /reviews response. */
export interface Review {
  id: number;
  rating: number;
  body: string;
  created_at: string;
}

/** One row of GET /admin/reviews. `user` is null when the account was deleted. */
export interface AdminReview extends Review {
  user: { email: string; display_name: string | null } | null;
}

/** GET /admin/reviews. Newest first. */
export interface AdminReviewPage {
  items: AdminReview[];
  page: number;
  total: number;
  has_more: boolean;
  average_rating: number | null;
}

export interface AuthResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

export interface Reason {
  code: string;
  label: string;
  detail: string | null;
}

export interface Salary {
  min: number | null;
  max: number | null;
  unit: string | null;
}

export interface PostingApplicationRef {
  id: number;
  status: string;
}

export interface Posting {
  id: string;
  title: string;
  company: { name: string; url: string | null };
  roles: string[];
  role_labels: string[];
  locations: string[];
  is_remote: boolean;
  terms: string[];
  degrees: string[];
  url: string;
  /** null when the source list did not give a date */
  date_posted: string | null;
  salary: Salary | null;
  /** Which list it came from. New lists bring new values; show unknown ones as they are. */
  source: string;
  /** An internship, or a full-time role for new graduates. */
  kind: PostingKind;
  /** null when the posting has not been scored for this user */
  score: number | null;
  reasons: Reason[];
  saved: boolean;
  application: PostingApplicationRef | null;
  /** Set when the link goes through an aggregator rather than the employer, e.g. "Jobright". */
  via: string | null;
  /** Which feeds it appears in. Both, for a data or product role at a bank. */
  verticals: Vertical[];
  /** Class years the posting names, e.g. [2029]. Empty when it names none. */
  class_of: number[];
  /** A program for first- and second-years (insight weeks, sophomore programs). */
  early_insight: boolean;
  /** ISO date. null when the source gives no deadline. */
  apply_deadline: string | null;
}

export type PostingKind = "internship" | "new_grad";

export interface Page<T> {
  items: T[];
  page: number;
  total: number;
  has_more: boolean;
}

export interface FeedStatus {
  state: "building" | "ready";
  pct: number;
  step: string;
}

export interface Interest {
  role: string;
  label?: string;
  rank: number;
}

export interface Resume {
  filename: string;
  uploaded_at: string;
  skills: string[];
  needs_ocr?: boolean;
}

export interface Profile {
  school: string | null;
  major: string | null;
  minor: string | null;
  degree_level: string | null;
  grad_year: number | null;
  gpa: number | null;
  target_terms: string[];
  preferred_locations: string[];
  remote_ok: boolean;
  interests: Interest[];
  resume: Resume | null;
  /** What they want to see. At least one; ["internship"] by default. */
  looking_for: PostingKind[];
  /** Which feeds they see. At least one. */
  verticals: Vertical[];
  profile_version: number;
}

export interface ProfileInput {
  school: string;
  major: string;
  minor?: string | null;
  degree_level: string;
  grad_year: number;
  gpa?: number | null;
  target_terms: string[];
  preferred_locations: string[];
  remote_ok: boolean;
  interests: { role: string; rank: number }[];
  looking_for: PostingKind[];
  verticals?: Vertical[];
  skills?: string[];
}

export interface ProfileAccepted {
  profile_version: number;
  state: "building" | "ready";
}

export interface Presign {
  upload_url: string;
  key: string;
  method: "PUT";
  headers: Record<string, string>;
}

export interface ApplicationEvent {
  id: number;
  kind: string;
  occurred_at: string;
  note: string | null;
  source: string;
}

export interface ApplicationSummary {
  id: number;
  posting: Posting;
  status: string;
  applied_at: string | null;
  last_event_at: string | null;
}

export interface ApplicationDetail {
  id: number;
  posting: Posting;
  status: string;
  applied_at: string | null;
  events: ApplicationEvent[];
  next_transitions: string[];
}

/** GET /stats — public, no auth. */
export interface Stats {
  active_postings: number;
  companies: number;
  role_families: number;
  updated_at: string | null;
}

/** One upstream list in GET /ingest/status. */
export interface IngestSource {
  source: string;
  last_success_at: string | null;
  last_attempt_at: string | null;
  fetched: number;
  upserted: number;
  deactivated: number;
  error: string | null;
}

/** GET /ingest/status — how fresh the listings are. */
export interface IngestStatus {
  last_success_at: string | null;
  next_due_at: string | null;
  interval_hours: number;
  auto: boolean;
  running: boolean;
  active_postings: number;
  sources: IngestSource[];
}

/** GET /feed `sort`. `recent` is the default: newest first, then score. */
export type FeedSort = "recent" | "score";

/** Dashboard filters — mirrors the GET /feed query params. */
export interface FeedFilters {
  roles: string[];
  location: string;
  term: string;
  min_score: number | null;
  remote: boolean;
  /** "" for any kind */
  kind: PostingKind | "";
  /** "" for every feed the profile has */
  vertical: Vertical | "";
}

// ---------- resumes ----------

export interface ResumeEntry {
  heading: string;
  right: string;
  sub: string;
  sub_right: string;
  lines: string[];
}

export interface ResumeSection {
  title: string;
  entries: ResumeEntry[];
}

/** A resume as structured text. Rendered to PDF or DOCX by the API. */
export interface ResumeDoc {
  name: string;
  contact: string[];
  sections: ResumeSection[];
}

/** The resume every tailored one is built from, plus every skill they have. */
export interface BaseResume extends ResumeDoc {
  skill_inventory: string[];
}

export interface ResumeSummary {
  id: number;
  name: string;
  created_at: string;
  updated_at: string;
  posting: { id: string; title: string; company: string } | null;
}

export interface ResumeFull extends ResumeSummary {
  doc: ResumeDoc;
}

export interface TailorReport {
  fit: string;
  changes: string[];
  gaps: string[];
  question: string | null;
}

export interface TailorResult {
  draft: ResumeDoc;
  report: TailorReport;
  suggested_name: string;
}

// ---------- admin: people ----------

export interface AdminUserRow {
  id: number;
  email: string;
  display_name: string | null;
  created_at: string;
  onboarded: boolean;
  school: string | null;
  major: string | null;
  grad_year: number | null;
  applications: number;
  saved: number;
  tailored_resumes: number;
  has_resume: boolean;
  last_active_at: string | null;
}

export interface AdminUserDetail {
  user: { id: number; email: string; display_name: string | null; created_at: string; is_admin: boolean };
  profile: Profile | null;
  saved: Posting[];
  applications: ApplicationDetail[];
  resumes: ResumeSummary[];
  reviews: Review[];
}

export interface ResumeFileLink {
  url: string;
  filename: string;
  expires_at: string;
}

// ---------- the assistant ----------

/** The read-only lookups the assistant can make; `looked_at` lists these. */
export type ChatTool =
  | "get_profile"
  | "list_applications"
  | "get_application"
  | "list_saved"
  | "search_feed"
  | "get_board_stats"
  | "list_top_employers";

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  created_at: string;
  /** What an answer was built from. Empty for the user's own messages. */
  looked_at: ChatTool[];
}

/** POST /chat */
export interface ChatReply {
  conversation_id: number;
  message: ChatMessage;
  looked_at: ChatTool[];
}

export interface ChatConversation {
  id: number;
  title: string;
  created_at: string;
  last_message_at: string;
}

export interface ChatConversationDetail extends ChatConversation {
  messages: ChatMessage[];
}

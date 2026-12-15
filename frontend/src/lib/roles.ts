// Mirror of backend/app/sources/roles.py ROLE_LABELS and ROLE_VERTICALS (the
// 29 real roles; `other` is deliberately excluded, since nobody picks "Other"
// as a field of interest). Keep in sync with the backend if the taxonomy
// changes.
import type { RoleKey, Vertical } from "./types";

export const ROLE_LABELS: Record<RoleKey, string> = {
  software: "Software Engineering",
  ai_ml_data: "AI / ML / Data Science",
  data_analytics: "Data & Business Analytics",
  hardware: "Hardware & Embedded",
  quant: "Quantitative Finance",
  product_management: "Product Management",
  program_management: "Technical Program Management",
  solutions_architecture: "Solutions & Sales Engineering",
  security: "Security",
  infra_devops: "Cloud, Infra & DevOps",
  design_ux: "Design & UX",
  it_support: "IT & Systems",
  tech_consulting: "Technology Consulting",
  research: "Research",
  ib_mna: "Investment Banking & M&A",
  private_capital: "Private Equity & Venture",
  equity_research: "Equity Research",
  asset_wealth_mgmt: "Asset & Wealth Management",
  actuarial_insurance: "Actuarial & Insurance",
  real_estate: "Real Estate",
  accounting_audit_tax: "Accounting, Audit & Tax",
  corporate_finance_fpa: "Corporate Finance & FP&A",
  risk_analytics: "Risk & Compliance",
  business_systems: "Business Systems",
  supply_chain_ops: "Operations & Supply Chain",
  human_resources: "Human Resources",
  marketing_brand: "Marketing & Communications",
  sales_bizdev: "Sales & Business Development",
  consulting_strategy: "Consulting & Strategy",
};

export const ROLE_KEYS = Object.keys(ROLE_LABELS) as RoleKey[];

/** Some roles belong to both feeds: a data analyst at a bank is both. */
const BOTH = new Set<RoleKey>([
  "data_analytics",
  "quant",
  "product_management",
  "actuarial_insurance",
  "risk_analytics",
  "business_systems",
]);
const BUSINESS_ONLY = new Set<RoleKey>(ROLE_KEYS.slice(ROLE_KEYS.indexOf("ib_mna")).filter((k) => !BOTH.has(k)));

export function roleVerticals(key: RoleKey): Vertical[] {
  if (BOTH.has(key)) return ["tech", "business"];
  return BUSINESS_ONLY.has(key) ? ["business"] : ["tech"];
}

/** Roles worth offering to someone who sees these feeds. */
export function rolesFor(verticals: Vertical[]): RoleKey[] {
  return ROLE_KEYS.filter((k) => roleVerticals(k).some((v) => verticals.includes(v)));
}

export const VERTICAL_LABELS: Record<Vertical, string> = {
  tech: "Tech",
  business: "Business and finance",
};

export function roleLabel(key: string): string {
  return (ROLE_LABELS as Record<string, string>)[key] ?? key;
}

export type Cell = string | number | boolean | null;
export type Row = Record<string, Cell>;
export type Column = {
  name: string; type: string; missing: number; missing_pct: number; unique: number; outliers: number;
  stats: Row; distribution: { label: string; count: number }[];
};
export type Profile = {
  rows: number; width: number; missing: number; missing_pct: number;
  duplicates: number; score: number; columns: Column[];
};
export type Definition = { label: string; meaning: string; unit: string; aggregations: string[]; confirmed: true };
export type Dataset = { id: string; name: string; current_version: number };
export type Snapshot = {
  dataset_id: string; name: string; version: number; current_version: number; source_bytes: number;
  label: string; digest: string; profile: Profile; definitions: Record<string, Definition>; created_at: string;
};
export type Version = Pick<Snapshot, "version" | "label" | "digest" | "created_at"> & { parent_version: number | null };
export type Operation = { action: string; columns?: string[]; method?: string | null; group_by?: string | null; version?: number };
export type Comparison = { before: Profile; after: Profile | null };
export type Plan = {
  id: string; input_version: number; request: string; origin: string; operations: Operation[];
  preview: Comparison; semantic_context: Record<string, Definition>;
};
export type Result = { kind: string; label?: string; unit?: string; rows: Row[] };
export type Event = {
  id: string; plan_id: string | null; input_version: number; output_version: number | null;
  status: string; duration_ms: number; detail: {
    label: string; error?: string; result?: Result; input_digest?: string; output_digest?: string;
  };
  origin?: string; request?: string; operations?: Operation[]; preview?: Comparison; created_at: string;
};
export type Preview = { version: number; total: number; columns: string[]; rows: Row[] };
export type Correlation = { columns: string[]; values: (number | null)[][] };

export const API = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
export const QUICK_START = ["Profile data quality issues", "Show revenue by region", "Explain missing values"];
export const CLEANING: Record<string, { label: string; methods?: Record<string, string> }> = {
  deduplicate: { label: "Remove duplicate rows" },
  drop_missing: { label: "Drop rows with missing values" },
  fill_missing: { label: "Fill missing values", methods: { median: "Median", mean: "Mean", mode: "Mode" } },
  drop_columns: { label: "Drop columns" },
  outliers: { label: "Treat outliers", methods: {
    iqr_clip: "IQR · clip to fences", iqr_drop: "IQR · remove rows",
    zscore_clip: "Z-score · clip to 3σ", zscore_drop: "Z-score · remove rows",
  } },
  scale: { label: "Scale numeric values", methods: { standard: "Standardize", minmax: "Min–max" } },
  encode: { label: "Encode labels", methods: { label: "Label encoding", onehot: "One-hot encoding" } },
};

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(API + path, init);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    const message = Array.isArray(error?.detail)
      ? error.detail.map((item: { msg: string }) => item.msg).join(" ")
      : error?.detail;
    throw new Error(message || `Request failed (${response.status}).`);
  }
  return response.json();
}

export const json = (body: unknown, method = "POST"): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

export const format = (value: Cell | undefined) => typeof value === "number"
  ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 }).format(value)
  : value == null ? "—" : String(value);

export const date = (value: string) => new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function describe(op: Operation) {
  if (op.action === "restore_version") return `Restore the contents of v${op.version}`;
  if (op.action === "group_summary") return `Calculate ${op.method} of ${op.columns?.[0]} by ${op.group_by}`;
  if (op.action === "missing_report") return "Summarize missing values by column";
  if (op.action === "profile_report") return "Summarize the dataset quality profile";
  const action = CLEANING[op.action];
  const method = op.method && action?.methods?.[op.method];
  return [action?.label || op.action, op.columns?.join(", "), method].filter(Boolean).join(" · ");
}

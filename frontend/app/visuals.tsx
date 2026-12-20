"use client";

import { useEffect, useRef, useState } from "react";
import { API, describe, format, type Cell, type Comparison, type Operation, type Profile, type Row } from "./model";

const shades = ["blue", "purple", "orange", "red"];
export const colors = ["#2563eb", "#7c3aed", "#16a34a", "#d97706", "#0891b2"];

export function Asset({ name }: { name: string }) {
  return <img alt="" aria-hidden="true" src={`/design/${name}.svg`} />;
}

export function Pill({ children, tone = "green" }: { children: React.ReactNode; tone?: string }) {
  return <span className={`pill ${tone}`}>{children}</span>;
}

export function Section({ title, subtitle, action }: { title: string; subtitle?: string; action?: React.ReactNode }) {
  return <div className="section-heading"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>;
}

export function Metrics({ profile, detailed = false }: { profile: Profile; detailed?: boolean }) {
  const numeric = profile.columns.filter((column) => ["Integer", "Float"].includes(column.type)).length;
  const categorical = profile.columns.filter((column) => ["Boolean", "Category", "Text"].includes(column.type)).length;
  const metrics = [
    ["Rows", format(profile.rows), "Total records"],
    ["Columns", format(profile.width), detailed ? `${numeric} numeric · ${categorical} categorical/text` : "Detected schema fields"],
    [detailed ? "Missing" : "Missing Values", `${format(profile.missing_pct)}%`, detailed
      ? `${profile.columns.filter((column) => column.missing).length} affected columns` : "Across all columns"],
    [detailed ? "Duplicates" : "Duplicate Rows", format(profile.duplicates), detailed
      ? `${format(profile.rows ? profile.duplicates / profile.rows * 100 : 0)}% of records` : "Potential duplicate records"],
  ];
  return <div className="metrics">{metrics.map(([label, value, caption], index) =>
    <div className={`card metric ${shades[index]}`} key={label}>
      <span>{label}</span><strong>{value}</strong><small>{caption}</small>
    </div>)}</div>;
}

export function Table({ columns, rows }: { columns: string[]; rows: Row[] }) {
  return <div className="table-scroll"><table className="data-table">
    <thead><tr>{columns.map((name) => <th key={name} scope="col">{name}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={index}>
      {columns.map((name) => <td key={name}><span className={row[name] == null ? "muted" : ""}>{format(row[name])}</span></td>)}
    </tr>)}</tbody>
  </table>{!rows.length && <p className="muted padded">No rows to display.</p>}</div>;
}

export function StatsComparison({ value, operations }: { value: Comparison; operations?: Operation[] }) {
  if (!value.after) return null;
  const selected = new Set(operations?.flatMap((op) => op.columns ?? []) ?? []);
  return <><div className="compare">
    {([["Before", value.before], ["After", value.after]] as const).map(([label, profile]) =>
      <div key={label} className={label.toLowerCase()}><b>{label}</b>
        <strong>{format(profile.missing)} missing</strong>
        <small>{format(profile.rows)} rows · {format(profile.width)} columns · {format(profile.duplicates)} duplicates</small>
      </div>)}
  </div>{selected.size > 0 && <details><summary>Column statistics before and after</summary><Table
    columns={["Column", "Missing before", "Missing after", "Mean before", "Mean after", "Median before", "Median after"]}
    rows={[...selected].map((name) => {
      const before = value.before.columns.find((col) => col.name === name);
      const after = value.after?.columns.find((col) => col.name === name);
      return { Column: name, "Missing before": before?.missing ?? null, "Missing after": after?.missing ?? null,
        "Mean before": before?.stats.mean ?? null, "Mean after": after?.stats.mean ?? null,
        "Median before": before?.stats["50%"] ?? null, "Median after": after?.stats["50%"] ?? null };
    })} /></details>}</>;
}

type Plot = {
  react: (element: HTMLElement, data: unknown[], layout: object, options: object) => Promise<void>;
  purge: (element: HTMLElement) => void;
};
let bundle: Promise<Plot> | undefined;

function plotly() {
  if (!bundle) bundle = new Promise<Plot>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = `${API}/plotly.js`;
    script.onload = () => {
      const library = (window as Window & { Plotly?: Plot }).Plotly;
      if (library) resolve(library);
      else {
        bundle = undefined;
        reject(new Error("The chart library did not initialize."));
      }
    };
    script.onerror = () => {
      script.remove();
      bundle = undefined;
      reject(new Error("The chart library did not load."));
    };
    document.head.append(script);
  });
  return bundle;
}

export function Chart({ title, data, layout }: { title: string; data: unknown[]; layout?: object }) {
  const root = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const element = root.current;
    if (!element) return;
    let active = true;
    let instance: Plot | undefined;
    plotly().then((library) => {
      if (!active) return;
      instance = library;
      return library.react(element, data, {
        height: 300, margin: { t: 20, r: 24, b: 64, l: 76 },
        paper_bgcolor: "transparent", plot_bgcolor: "transparent",
        font: { family: "Inter, system-ui, sans-serif", color: "#475569", size: 12 },
        ...layout,
      }, { responsive: true, displaylogo: false, displayModeBar: false });
    }).catch((reason: Error) => { if (active) setError(reason.message); });
    return () => { active = false; instance?.purge(element); };
  }, [data, layout]);
  return <div><div ref={root} aria-label={title} role="img" />{error && <p role="alert">{error}</p>}</div>;
}

export function Matrix({ names, values }: { names: string[]; values: (Cell | null)[][] }) {
  if (names.length < 2) return <p className="muted">At least two numeric columns are needed for a correlation heatmap.</p>;
  let rowLabel = "Column";
  while (names.includes(rowLabel)) rowLabel += " label";
  return <><Chart title="Pearson correlation heatmap" data={[{
    type: "heatmap", x: names, y: names, z: values, zmin: -1, zmax: 1,
    colorscale: [[0, "#c2410c"], [0.5, "#f1f5f9"], [1, "#2563eb"]],
    hoverongaps: false, hovertemplate: "%{x} × %{y}: %{z:.3f}<extra></extra>",
  }]} layout={{ yaxis: { autorange: "reversed", automargin: true }, xaxis: { automargin: true } }} />
    <details><summary>View correlation values</summary><Table
      columns={[rowLabel, ...names]}
      rows={names.map((name, index) => ({ ...Object.fromEntries(names.map((col, j) => [col, values[index][j]])), [rowLabel]: name }))}
    /></details></>;
}

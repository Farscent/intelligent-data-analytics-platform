"use client";

import { useEffect, useState, type FormEvent } from "react";
import { API, QUICK_START, CLEANING, api, date, describe, format, json, type Correlation,
  type Definition, type Event, type Operation, type Plan, type Preview, type Result, type Snapshot, type Version } from "./model";
import { Asset, Chart, colors, Matrix, Metrics, Pill, Section, StatsComparison, Table } from "./visuals";

export type Screen = "Dashboard" | "Dataset" | "Data Profile" | "AI Analysis" | "History" | "Settings";
export type Task = (run: () => Promise<void>) => Promise<void>;
type Actions = { go: (screen: Screen) => void; ask: (prompt: string) => void; upload: () => void };

export function Dashboard({ snapshot, events, actions }: { snapshot: Snapshot; events: Event[]; actions: Actions }) {
  const { profile, name, source_bytes, version, current_version } = snapshot;
  return <>
    <section className="card overview">
      <div className="file-icon">{name.split(".").at(-1)?.toUpperCase()}</div>
      <div className="file-copy"><small>{version === current_version ? "Active dataset" : `Archived version v${version}`}</small>
        <h2>{name}</h2><p>{format(profile.rows)} rows <i>•</i> {profile.width} columns <i>•</i> {format(source_bytes / 1000)} KB uploaded <i>•</i> v{version}</p>
        <Pill>Ready for analysis</Pill></div>
      <div className="actions overview-actions"><button className="button" onClick={actions.upload}>Upload New Dataset</button>
        <button className="button primary" onClick={() => actions.go("Dataset")}>Open Dataset</button></div>
    </section>
    <Metrics profile={profile} />
    <div className="split dashboard-grid">
      <section className="card dashboard-bottom">
        <Section title="Recent Analysis" subtitle="Previously executed analytical tasks" />
        <div className="activity-list">{events.slice(0, 4).map((event, index) =>
          <button className="activity" key={event.id} onClick={() => actions.go("History")}>
            <Asset name={`0-imgAnalysisIcon${index || ""}`} />
            <span><strong>{event.detail.label}</strong><small>{date(event.created_at)}</small></span>
            <Pill tone={event.status === "failed" ? "red" : event.status === "rejected" ? "gray" : "green"}>
              {event.status === "uploaded" || event.status === "executed" ? "Completed" : event.status}
            </Pill>
          </button>)}</div>
        <button className="button" onClick={() => actions.go("History")}>View All History</button>
      </section>
      <section className="card quick dashboard-bottom">
        <div className="quick-title"><span className="asset-label"><Asset name="0-imgAiBadge" /><b>AI</b></span><h2>Ask your dataset</h2></div>
        <p className="muted">Use natural language to clean, transform, visualize, or explore the uploaded data.</p>
        <div className="suggestions">{QUICK_START.map((prompt) =>
          <button key={prompt} onClick={() => actions.ask(prompt)}>{prompt}<span>→</span></button>)}</div>
        <button className="button primary full" onClick={() => actions.go("AI Analysis")}>Start AI Analysis</button>
        <small>Every result is grounded in executed analysis.</small>
      </section>
    </div>
  </>;
}

export function ProfileScreen({ snapshot, actions }: { snapshot: Snapshot; actions: Actions }) {
  const { profile } = snapshot;
  const [details, setDetails] = useState(false);
  const [active, setActive] = useState(profile.columns[0]?.name || "");
  const [corr, setCorr] = useState<Correlation>();
  const [error, setError] = useState("");
  const column = profile.columns.find((item) => item.name === active) ?? profile.columns[0];
  const candidate = profile.columns.find((item) => item.missing > 0 && item.unique > 0);
  const issues = [
    ...profile.columns.filter((item) => item.missing).map((item) => ({
      title: `Missing values in ${item.name}`, count: `${format(item.missing)} values`, asset: "1-imgIssueDot",
    })),
    ...profile.columns.filter((item) => item.outliers).map((item) => ({
      title: `${item.name} extreme values`, count: `${format(item.outliers)} records`, asset: "1-imgIssueDot1",
    })),
    ...(profile.duplicates ? [{ title: "Duplicate records", count: `${format(profile.duplicates)} rows`, asset: "1-imgIssueDot2" }] : []),
  ];
  const recommendation = candidate ? `Handle missing values in ${candidate.name}` : profile.duplicates ? "Remove duplicate rows" : "Profile data quality issues";
  const missing = profile.columns.filter((item) => item.missing).sort((a, b) => b.missing - a.missing);

  useEffect(() => {
    if (!details) return;
    let active = true;
    api<Correlation>(`/datasets/${snapshot.dataset_id}/correlation?version=${snapshot.version}`)
      .then((value) => { if (active) setCorr(value); })
      .catch((reason: Error) => { if (active) setError(reason.message); });
    return () => { active = false; };
  }, [details, snapshot.dataset_id, snapshot.version]);

  function showDetails() {
    setDetails(true);
    requestAnimationFrame(() => document.getElementById("profile-details")?.scrollIntoView());
  }

  return <>
    <Metrics profile={profile} detailed />
    <div className="split profile-grid">
      <section className="card column-profile">
        <Section title="Column Profile" subtitle="Detected schema, completeness, uniqueness, and distributions" />
        <div className="table-scroll"><table className="profile-table">
          <thead><tr>{["Column", "Type", "Missing", "Unique", "Distribution"].map((field) => <th scope="col" key={field}>{field}</th>)}</tr></thead>
          <tbody>{profile.columns.slice(0, 5).map((item, index) => <tr key={item.name}>
            <td><strong>{item.name}</strong></td><td><Pill tone="gray">{item.type}</Pill></td>
            <td className={item.missing ? "text-orange" : "text-green"}>{format(item.missing_pct)}%</td>
            <td>{format(item.unique)}</td><td><div className="meter"
              title={item.distribution.map(({ label, count }) => `${label}: ${count}`).join("\n") || "No observed values"}
              aria-label={`Share covered by the displayed distribution for ${item.name}`}>
              <span style={{ width: `${100 * item.distribution.reduce((sum, bucket) => sum + bucket.count, 0)
                / Math.max(1, profile.rows)}%`, background: colors[index] }} />
            </div></td>
          </tr>)}</tbody>
        </table></div>
        <div className="actions"><button className="button" onClick={showDetails}>View Full Column Details</button>
          <button className="button primary" onClick={() => actions.ask(QUICK_START[0])}>Ask AI About Profile</button></div>
      </section>
      <div className="stack profile-side">
        <section className="card quality"><Section title="Data Quality Score" subtitle="Overall profile health" />
          <div className="quality-body"><div className="score-ring">
            <Asset name="1-imgScoreRingOuter" /><Asset name="1-imgScoreRingInner" />
            <div><strong>{profile.score}</strong><small>/100</small></div>
          </div><div><strong>{profile.score >= 90 ? "Good quality" : "Review recommended"}</strong>
            <p className="muted">Based on missing cells and duplicate rows.</p></div></div>
        </section>
        <section className="card issues"><Section title="Detected Issues" subtitle={`${issues.length} items require attention`} />
          <ul>{issues.slice(0, 3).map((issue) => <li key={issue.title}><Asset name={issue.asset} /><strong>{issue.title}</strong><small>{issue.count}</small></li>)}</ul>
          <button className="button" onClick={showDetails}>View Recommendations</button>
        </section>
      </div>
    </div>
    <section className="recommend"><div><strong>Recommended next step</strong>
      <p>{candidate ? `Review missing values in ${candidate.name} and preview a cleaning plan before approving it.`
        : profile.duplicates ? "Review duplicate rows before applying a cleaning plan." : "Review the profile before starting an analysis."}</p></div>
      <button className="button primary" onClick={() => actions.ask(recommendation)}>Review Recommendation</button></section>
    {details && <div id="profile-details" className="stack">
      <section className="card"><Section title="Column Details" subtitle="Descriptive statistics and missing values across the dataset" />
        <Table columns={["Column", "Type", "Missing", "Missing %", "Unique", "IQR outliers"]} rows={profile.columns.map((item) => ({
          Column: item.name, Type: item.type, Missing: item.missing, "Missing %": item.missing_pct,
          Unique: item.unique, "IQR outliers": item.outliers,
        }))} />
      </section>
      {column && <section className="card"><Section title="Descriptive Statistics" action={
        <select aria-label="Profile column" value={column.name} onChange={(e) => setActive(e.target.value)}>
          {profile.columns.map((item) => <option key={item.name}>{item.name}</option>)}</select>
      } />
        <div className="split"><Table columns={["Statistic", "Value"]} rows={Object.entries(column.stats).map(([key, Value]) => ({ Statistic: key, Value }))} />
          <Chart title={`Distribution of ${column.name}`} data={[{
            type: "bar", x: column.distribution.map((item) => item.label), y: column.distribution.map((item) => item.count),
            marker: { color: colors[0] }, hovertemplate: "%{x}: %{y}<extra></extra>",
          }]} /></div>
      </section>}
      <section className="card"><Section title="Missing-Value Report" subtitle="Number of missing cells by column" />
        {missing.length ? <Chart title="Missing values by column" data={[{
          type: "bar", x: missing.map((item) => item.name), y: missing.map((item) => item.missing),
          marker: { color: "#d97706" },
        }]} /> : <p className="muted">This version has no missing cells.</p>}
      </section>
      <section className="card"><Section title="Correlation" subtitle="Pearson coefficients use paired observations. Undefined coefficients appear blank." />
        {error ? <p role="alert">{error}</p> : corr ? <Matrix names={corr.columns} values={corr.values} /> : <p>Loading correlation…</p>}
      </section>
    </div>}
  </>;
}

type ReviewProps = { plan?: Plan; busy: boolean; decide: (plan: Plan, approve: boolean) => void };

function OperationCode({ label, operations }: { label: string; operations: Operation[] }) {
  return <div className="plan-code"><span>{label}</span><pre>{operations.map((op) =>
    JSON.stringify(op, (_, value) => value === null || (Array.isArray(value) && !value.length) ? undefined : value)
  ).join("\n")}</pre></div>;
}

export function Review({ plan, busy, decide }: ReviewProps) {
  if (!plan) return null;
  return <div className="review">
    <ol>{plan.operations.map((op, index) => <li key={index}>{describe(op)}</li>)}</ol>
    <StatsComparison value={plan.preview} operations={plan.operations} />
    <OperationCode label={`Validated operation plan · v${plan.input_version}`} operations={plan.operations} />
    <div className="actions"><button disabled={busy} className="button primary" onClick={() => decide(plan, true)}>
      {plan.preview.after ? "Approve & Execute" : "Execute Analysis"}</button>
      <button disabled={busy} className="button" onClick={() => decide(plan, false)}>Reject Plan</button></div>
  </div>;
}

export function DatasetScreen({ snapshot, busy, task, propose, review, pending, openPlan }: {
  snapshot: Snapshot; busy: boolean; task: Task; propose: (ops: Operation[]) => Promise<void>;
  review: React.ReactNode; pending: Plan[]; openPlan: (plan: Plan) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [preview, setPreview] = useState<Preview>();
  const [error, setError] = useState("");
  const [operation, setOperation] = useState("deduplicate");
  const [columns, setColumns] = useState<string[]>([]);
  const [method, setMethod] = useState("median");
  const [operations, setOperations] = useState<Operation[]>([]);
  const option = CLEANING[operation];
  const isHead = snapshot.version === snapshot.current_version;
  const base = `/datasets/${snapshot.dataset_id}`;
  useEffect(() => {
    let active = true;
    api<Preview>(`${base}/preview?version=${snapshot.version}&offset=${offset}`).then((value) => {
      if (active) { setPreview(value); setError(""); }
    }).catch((reason: Error) => { if (active) setError(reason.message); });
    return () => { active = false; };
  }, [base, snapshot.version, offset]);

  function selectAction(value: string) {
    setOperation(value);
    setColumns([]);
    setMethod(Object.keys(CLEANING[value].methods ?? {})[0] ?? "");
  }
  function addOperation() {
    setOperations([...operations, { action: operation, columns, ...(option.methods ? { method } : {}) }]);
    setColumns([]);
  }

  return <>
    <section className="card"><Section title="Dataset Preview" subtitle={`${snapshot.name} · v${snapshot.version}`} action={
      <a className="button" href={`${API}${base}/download?version=${snapshot.version}`}>Download Parquet</a>
    } />
      {error ? <p role="alert">{error}</p> : preview ? <>
        <Table columns={preview.columns} rows={preview.rows} />
        <div className="pagination"><small>{preview.total ? offset + 1 : 0}–{Math.min(offset + 20, preview.total)} of {format(preview.total)} rows</small>
          <div className="actions"><button className="button" disabled={!offset} onClick={() => setOffset(offset - 20)}>Previous</button>
            <button className="button" disabled={offset + 20 >= preview.total} onClick={() => setOffset(offset + 20)}>Next</button></div></div>
      </> : <p>Loading rows…</p>}
    </section>
    {isHead && <section className="card"><Section title="Clean Dataset" subtitle="Add steps in execution order and review their combined effect before approval." />
      <div className="form-grid"><label>Operation<select aria-label="Operation" value={operation} onChange={(e) => selectAction(e.target.value)}>
        {Object.entries(CLEANING).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}</select></label>
        {option.methods && <label>Method<select aria-label="Method" value={method} onChange={(e) => setMethod(e.target.value)}>
          {Object.entries(option.methods).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>}
      </div>
      {operation !== "deduplicate" && <fieldset><legend>Columns</legend><div className="check-list">
        {snapshot.profile.columns.map(({ name }) => <label key={name}><input type="checkbox" checked={columns.includes(name)}
          onChange={(e) => setColumns(e.target.checked ? [...columns, name] : columns.filter((item) => item !== name))} />{name}</label>)}
      </div></fieldset>}
      <button className="button" disabled={operations.length >= 12 || (operation !== "deduplicate" && !columns.length)} onClick={addOperation}>Add Step</button>
      {!!operations.length && <><ol className="operation-list">{operations.map((item, index) => <li key={index}>{describe(item)}
        <button className="link" aria-label={`Remove step ${index + 1}`} onClick={() => setOperations(operations.filter((_, i) => i !== index))}>Remove</button></li>)}</ol>
        <button className="button primary" disabled={busy} onClick={() => void task(async () => {
          await propose(operations);
          setOperations([]);
        })}>Preview Cleaning Plan</button></>}
      {review}
    </section>}
    {!!pending.length && <section className="card"><Section title="Pending Plans" subtitle="Resume saved reviews for this version" />
      <ul className="plain-list">{pending.map((plan) => <li key={plan.id}><button className="link" onClick={() => openPlan(plan)}>
        {plan.request} · {plan.operations.map(describe).join("; ")}</button></li>)}</ul>
    </section>}
  </>;
}

function ResultView({ result }: { result: Result }) {
  const columns = Object.keys(result.rows[0] ?? {});
  if (!columns.length) return <p className="muted">No groups had a nonmissing label.</p>;
  if (result.kind !== "group_summary") return <Table columns={columns} rows={result.rows} />;
  return <><Chart title={result.label || "Grouped result"} data={[{
    type: "bar", orientation: "h", y: result.rows.map((row) => row.category), x: result.rows.map((row) => row.value),
    marker: { color: result.rows.map((_, i) => colors[i % colors.length]) },
  }]} layout={{ height: Math.min(460, Math.max(164, result.rows.length * 23 + 52)),
    margin: { t: 10, l: 105, b: 42, r: 25 }, yaxis: { autorange: "reversed", automargin: true },
    xaxis: { title: { text: [result.label, result.unit].filter(Boolean).join(" · ") } } }} />
    <details><summary>View result table</summary><Table columns={["category", "value", "observations"]} rows={result.rows} /></details></>;
}

export function AssistantScreen({ snapshot, prompt, setPrompt, submit, busy, review, plan, outcome, go }: {
  snapshot: Snapshot; prompt: string; setPrompt: (prompt: string) => void; submit: (event: FormEvent) => void;
  busy: boolean; review: React.ReactNode; plan?: Plan; outcome?: Event; go: (screen: Screen) => void;
}) {
  const { definitions } = snapshot;
  const profile = plan?.preview.before ?? snapshot.profile;
  const context = plan?.semantic_context ?? definitions;
  const relevant = [...new Set(plan?.operations.flatMap((op) => [...(op.columns ?? []), ...(op.group_by ? [op.group_by] : [])])
    ?? Object.keys(context))];
  return <div className="split assistant-grid">
    <section className="card conversation">
      <Section title="Conversation" subtitle="Ask questions or request transformations in natural language"
        action={<Pill>Validated operations</Pill>} />
      {plan ? <>
        <div className="bubble user-bubble"><small>You</small><p>{plan.request}</p></div>
        <div className="bubble agent-bubble"><small>Analytical Agent</small><p><b>Proposed execution plan</b></p>
          <ol>{plan.operations.map((op, index) => <li key={index}>{describe(op)}</li>)}</ol>
        </div>
        {!outcome && review}
        {outcome && <OperationCode label={`Validated operation plan · v${plan.input_version}`} operations={plan.operations} />}
      </> : <div className="suggestions">{QUICK_START.map((suggestion) => <button key={suggestion}
        onClick={() => setPrompt(suggestion)}>{suggestion}<span>→</span></button>)}</div>}
      {outcome && <div className="result"><Section title="Execution Result"
        action={<Pill tone={outcome.status === "executed" ? "green" : "gray"}>{outcome.status}</Pill>} />
        {outcome.detail.error ? <p role="alert">{outcome.detail.error}</p> : outcome.detail.result
          ? <ResultView result={outcome.detail.result} /> : outcome.output_version
            ? <p>Created v{outcome.output_version}. <button className="link" onClick={() => go("History")}>View lineage</button></p>
            : <p>Plan rejected.</p>}
      </div>}
      <form className="compose" onSubmit={submit}><label htmlFor="prompt">Ask your dataset</label>
        <div><textarea id="prompt" value={prompt} maxLength={800} onChange={(e) => setPrompt(e.target.value)}
          placeholder="Compare average revenue across regions." required rows={2} />
          <button className="button primary" disabled={busy || !prompt.trim()}>Propose Plan</button></div>
      </form>
    </section>
    <aside className="card context"><Section title="Dataset Context" subtitle={`Grounding used by the agent · v${plan?.input_version ?? snapshot.version}`} />
      <dl className="pairs"><div><dt>Rows</dt><dd>{format(profile.rows)}</dd></div><div><dt>Columns</dt><dd>{profile.width}</dd></div>
        <div><dt>Missing</dt><dd className="text-orange">{format(profile.missing_pct)}%</dd></div></dl>
      <h3>Relevant Columns</h3><div className="chips">{relevant.map((name, index) => <Pill key={name}
        tone={index % 2 ? "blue-soft" : "purple-soft"}>{name}</Pill>)}</div>
      <h3>Semantic Definitions</h3>
      {relevant.filter((name) => Boolean(context[name])).map((name) => <div key={name} className="semantic">
        <strong>{context[name].label}</strong><p>{context[name].meaning}</p>
        {context[name].aggregations.length > 0 && <small>Aggregation · {context[name].aggregations.join(" / ")}</small>}</div>)}
      {!relevant.some((name) => context[name]) && <p className="muted">Confirm a grouping and metric definition in Settings to run grouped analyses.</p>}
      <button className="button full" onClick={() => go("Settings")}>Manage Definitions</button>
      <h3>Execution Evidence</h3>
      <ul className="evidence">{(plan ? ["Plan validated"] : []).concat(outcome?.status === "executed"
        ? ["Operations executed", "Results computed", "Execution logged"] : []).map((item) =>
          <li key={item}><Asset name="2-imgEvidenceDot" />{item}</li>)}</ul>
      <button className="button full" onClick={() => go("History")}>Execution Details</button>
    </aside>
  </div>;
}

export function HistoryScreen({ snapshot, versions, events, openVersion, restoreVersion, busy }: {
  snapshot: Snapshot; versions: Version[]; events: Event[]; openVersion: (version: number) => void;
  restoreVersion: (version: number) => void; busy: boolean;
}) {
  const [eventId, setEvent] = useState("");
  const event = events.find((item) => item.id === eventId) ?? events[0];
  const selectedVersion = event?.output_version ?? event?.input_version ?? snapshot.version;
  const base = `${API}/datasets/${snapshot.dataset_id}`;
  return <>
    <section className="card lineage"><Section title="Dataset Lineage" subtitle="Each approved transformation creates a new dataset version" />
      <div className="timeline">{versions.map((version, index) => {
        const entry = events.find((item) => item.output_version === version.version);
        return <div className="line-step" key={version.version}><button className="node" aria-pressed={selectedVersion === version.version}
          onClick={() => entry && setEvent(entry.id)}><span className="asset-label"><Asset name={`3-imgVersionPoint${index % 3 || ""}`} /><b>v{version.version}</b></span>
          <strong>{version.label}</strong></button>{version.parent_version && <Pill>Approved</Pill>}</div>;
      })}</div>
    </section>
    {event && <div className="split history-grid">
      <section className="card transformation"><Section title="Selected Transformation"
        subtitle={`v${selectedVersion} — ${event.detail.label}`}
        action={<Pill tone={event.status === "failed" ? "red" : event.status === "rejected" ? "gray" : "green"}>
          {event.status === "executed" && event.output_version ? "Approved" : event.status}</Pill>} />
        <h3>User Request</h3><blockquote>{event.request || "Original dataset upload"}</blockquote>
        {event.operations && <><h3>Operations</h3><ol>{event.operations.map((op, index) => <li key={index}>{describe(op)}</li>)}</ol></>}
        {event.preview && <StatsComparison value={event.preview} operations={event.operations} />}
        {event.operations && <OperationCode label="Recorded operation plan" operations={event.operations} />}
        {event.detail.result && <details><summary>Recorded result</summary><ResultView result={event.detail.result} /></details>}
        <div className="actions history-actions">
          {selectedVersion < snapshot.current_version && <button className="button danger" disabled={busy}
            onClick={() => restoreVersion(selectedVersion)}>Review Restore to v{selectedVersion}</button>}
          <a className="button" href={`${base}/download?version=${selectedVersion}`}>Download v{selectedVersion}</a>
          <button className="button primary" onClick={() => openVersion(selectedVersion)}>Open Dataset</button>
        </div>
      </section>
      <section className="card execution"><Section title="Execution Evidence" subtitle="Verifiable provenance for this operation" />
        <div className={`execution-status ${event.status === "failed" ? "failed" : ""}`}>
          {["executed", "uploaded"].includes(event.status) && <span className="asset-label"><Asset name="3-imgSuccessDot" /><b>✓</b></span>}
          <div><strong>{event.status === "executed" ? "Execution successful" : event.status === "uploaded" ? "Snapshot recorded" : event.status}</strong>
            <small>{event.detail.error || `Runtime: ${format(event.duration_ms)} ms`}</small></div></div>
        <h3>Provenance</h3>
        <dl className="pairs ruled">{Object.entries({
          "Requested by": "User", "Generated by": event.origin || "Upload",
          "Input version": `v${event.input_version}`, "Output version": event.output_version ? `v${event.output_version}` : "—",
          "Recorded at": date(event.created_at),
        }).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        <h3>Reproducibility</h3><p className="muted">The operation, result, and dataset versions are stored in the execution record.</p>
        <details><summary>View Full Execution Log</summary><pre className="log">{JSON.stringify(event, null, 2)}</pre></details>
        <label className="log-selector">Select execution<select aria-label="Select execution" value={event.id} onChange={(e) => setEvent(e.target.value)}>
          {events.map((entry) => <option value={entry.id} key={entry.id}>{entry.detail.label} · {date(entry.created_at)}</option>)}</select></label>
      </section>
    </div>}
  </>;
}

export function SettingsScreen({ snapshot, task, refresh, busy }: {
  snapshot: Snapshot; task: Task; refresh: () => Promise<void>; busy: boolean;
}) {
  const column = snapshot.profile.columns[0]?.name ?? "";
  const [selected, setSelected] = useState(column);
  const initial = snapshot.definitions[column];
  const [label, setLabel] = useState(initial?.label ?? column);
  const [meaning, setMeaning] = useState(initial?.meaning ?? "");
  const [unit, setUnit] = useState(initial?.unit ?? "");
  const [methods, setMethods] = useState(initial?.aggregations ?? []);
  const [confirmed, setConfirmed] = useState(Boolean(initial?.confirmed));
  const [saved, setSaved] = useState(false);
  const historical = snapshot.version !== snapshot.current_version;
  function choose(name: string) {
    const existing = snapshot.definitions[name];
    setSelected(name); setLabel(existing?.label ?? name); setMeaning(existing?.meaning ?? "");
    setUnit(existing?.unit ?? ""); setMethods(existing?.aggregations ?? []);
    setConfirmed(Boolean(existing?.confirmed)); setSaved(false);
  }
  function save(event: FormEvent) {
    event.preventDefault();
    void task(async () => {
      await api<Definition>(`/datasets/${snapshot.dataset_id}/definition?version=${snapshot.version}&column=${encodeURIComponent(selected)}`,
        json({ label, meaning, unit, aggregations: methods, confirmed }, "PUT"));
      await refresh();
      setSaved(true);
    });
  }
  return <section className="card settings"><Section title="Semantic Definitions"
    subtitle="Describe what a column measures and confirm which aggregations the planner can use." />
    {historical && <p className="muted">Open the current version to change definitions.</p>}
    <form onSubmit={save} onChange={() => setSaved(false)}>
      <div className="form-grid"><label>Column<select value={selected} onChange={(e) => choose(e.target.value)}>
        {snapshot.profile.columns.map(({ name }) => <option key={name}>{name}</option>)}</select></label>
        <label>Semantic label<input value={label} maxLength={80} required onChange={(e) => setLabel(e.target.value)} /></label>
        <label>Unit<input value={unit} maxLength={40} onChange={(e) => setUnit(e.target.value)} /></label></div>
      <label>Meaning<textarea value={meaning} maxLength={500} required rows={3} onChange={(e) => setMeaning(e.target.value)} /></label>
      <fieldset><legend>Permitted aggregations</legend><div className="check-list">{["sum", "mean", "min", "max", "count"].map((method) =>
        <label key={method}><input type="checkbox" checked={methods.includes(method)} onChange={(e) =>
          setMethods(e.target.checked ? [...methods, method] : methods.filter((item) => item !== method))} />{method}</label>)}</div></fieldset>
      <label className="confirm"><input type="checkbox" checked={confirmed} required onChange={(e) => setConfirmed(e.target.checked)} />
        I confirm this definition and its permitted aggregations.</label>
      <div className="actions"><button className="button primary" disabled={busy || historical || !confirmed}>Save Definition</button>
        {saved && <span role="status" className="text-green">Definition saved.</span>}</div>
    </form>
  </section>;
}

"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, json, type Dataset, type Event, type Operation, type Plan, type Snapshot, type Version } from "./model";
import { AssistantScreen, Dashboard, DatasetScreen, HistoryScreen, ProfileScreen, Review,
  SettingsScreen, type Screen } from "./screens";
import { Asset, Pill } from "./visuals";

const screens: Screen[] = ["Dashboard", "Dataset", "Data Profile", "AI Analysis", "History", "Settings"];
const titles: Record<Screen, [string, string]> = {
  Dashboard: ["Sales Analysis", "Project overview and recent analytical activity"],
  Dataset: ["Dataset", "Preview tabular data and prepare cleaning operations"],
  "Data Profile": ["Data Profile", "Deterministic schema and data-quality profiling"],
  "AI Analysis": ["AI Analysis", "Execution-grounded conversational analytics"],
  History: ["Transformation History", "Review dataset lineage, execution evidence, and approved changes"],
  Settings: ["Settings", "Manage dataset context and confirmed semantic definitions"],
};

export default function App() {
  const [screen, setScreen] = useState<Screen>("Dashboard");
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [versions, setVersions] = useState<Version[]>([]);
  const [events, setEvents] = useState<Event[]>([]);
  const [pending, setPending] = useState<Plan[]>([]);
  const [plan, setPlan] = useState<Plan>();
  const [outcome, setOutcome] = useState<Event>();
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(true);
  const [uploadOpen, setUploadOpen] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const modal = useRef<HTMLDialogElement>(null);
  const inFlight = useRef(false);

  const load = useCallback(async (id: string, version?: number) => {
    const base = `/datasets/${id}`;
    const saved = await api<Snapshot>(base + (version ? `?version=${version}` : ""));
    const [lineage, history, waiting] = await Promise.all([
      api<Version[]>(`${base}/versions`), api<Event[]>(`${base}/history`),
      api<Plan[]>(`${base}/plans?version=${saved.version}`),
    ]);
    setSnapshot(saved); setVersions(lineage); setEvents(history); setPending(waiting);
    localStorage.setItem("idap.dataset", id);
  }, []);

  const task = useCallback(async (run: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(""); setNotice(""); setBusy(true);
    try { await run(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Request failed."); }
    finally { inFlight.current = false; setBusy(false); }
  }, []);

  const start = useCallback(() => task(async () => {
    const list = await api<Dataset[]>("/datasets");
    setDatasets(list);
    const preferred = list.find((item) => item.id === localStorage.getItem("idap.dataset")) ?? list[0];
    if (preferred) await load(preferred.id);
  }), [load, task]);

  useEffect(() => { void start(); }, [start]);
  useEffect(() => {
    const dialog = modal.current;
    if (uploadOpen && !dialog?.open) dialog?.showModal();
    else if (!uploadOpen && dialog?.open) dialog.close();
  }, [uploadOpen]);

  function go(next: Screen) {
    setScreen(next);
    setNotice("");
    setError("");
    window.scrollTo(0, 0);
  }
  function clearPlan() { setPlan(undefined); setOutcome(undefined); }
  function openPlan(value: Plan) {
    setPlan(value); setOutcome(undefined);
    go(value.origin === "manual" ? "Dataset" : "AI Analysis");
  }

  async function addDataset(init?: RequestInit) {
    const added = await api<Dataset>(init ? "/datasets" : "/demo", init ?? json({}));
    setDatasets(await api<Dataset[]>("/datasets"));
    await load(added.id);
    setUploadOpen(false); clearPlan(); go("Dashboard");
    setNotice(`Loaded ${added.name}.`);
  }

  function upload(event: FormEvent) {
    event.preventDefault();
    const selected = file.current?.files?.[0];
    if (!selected) return;
    if (selected.size > 100_000_000) { setError("Upload a file of at most 100 MB."); return; }
    const body = new FormData();
    body.append("file", selected);
    void task(() => addDataset({ method: "POST", body }));
  }

  function ask(value: string) {
    setPrompt(value); clearPlan(); go("AI Analysis");
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!snapshot) return;
    void task(async () => {
      const proposed = await api<Plan>(`/datasets/${snapshot.dataset_id}/assistant`,
        json({ prompt, version: snapshot.version }));
      setPlan(proposed); setOutcome(undefined);
      await load(snapshot.dataset_id, snapshot.version);
    });
  }

  async function propose(operations: Operation[]) {
    if (!snapshot) return;
    const proposed = await api<Plan>(`/datasets/${snapshot.dataset_id}/plans`,
      json({ operations, version: snapshot.version }));
    setPlan(proposed); setOutcome(undefined);
    await load(snapshot.dataset_id, snapshot.version);
  }

  function decide(value: Plan, approve: boolean) {
    if (!snapshot) return;
    void task(async () => {
      const event = await api<Event>(`/plans/${value.id}/decision`, json({ approve }));
      setOutcome(event);
      await load(snapshot.dataset_id, event.output_version ?? snapshot.version);
      if (event.detail.error) setError(event.detail.error);
      else setNotice(event.output_version ? `Version v${event.output_version} created.`
        : approve ? "Analysis completed and recorded in History." : "Plan rejected.");
    });
  }

  function openVersion(version: number) {
    if (!snapshot) return;
    void task(async () => { await load(snapshot.dataset_id, version); clearPlan(); go("Dataset"); });
  }

  function restoreVersion(version: number) {
    if (!snapshot) return;
    void task(async () => {
      const proposed = await api<Plan>(`/datasets/${snapshot.dataset_id}/restore`,
        json({ current: snapshot.current_version, target: version }));
      await load(snapshot.dataset_id);
      openPlan(proposed);
    });
  }

  const key = snapshot ? `${snapshot.dataset_id}:${snapshot.version}` : "";
  const actions = { go, ask, upload: () => setUploadOpen(true) };
  const currentPlan = plan?.input_version === snapshot?.version && !outcome ? plan : undefined;
  const review = <Review plan={currentPlan} busy={busy} decide={decide} />;
  const title = screen === "Dashboard" && snapshot && snapshot.name !== "sales_2026.csv" ? "Project Dashboard" : titles[screen][0];

  return <div className="shell">
    <a className="skip" href="#main">Skip to content</a>
    <aside className="sidebar">
      <div className="brand"><strong>IDAP</strong><small>Intelligent Data Analytics</small></div>
      <nav aria-label="Main navigation">{screens.map((item) => <button key={item}
        aria-current={screen === item ? "page" : undefined} onClick={() => go(item)}>
        <Asset name={screen === item ? "0-imgNavDot" : "0-imgNavDot1"} />{item}</button>)}</nav>
      <div className="user"><span className="asset-label"><Asset name="0-imgAvatar" /><b>FA</b></span>
        <div><strong>Farhan</strong><small>Analyst</small></div></div>
    </aside>
    <div className="workspace">
      <header className="top"><div><h1>{title}</h1><p>{titles[screen][1]}</p></div>
        {snapshot && <div className="dataset-picker"><Asset name="0-imgStatusDot" />
          <select aria-label="Active dataset" value={snapshot.dataset_id} disabled={busy} onChange={(e) => {
            const id = e.target.value;
            void task(async () => { await load(id); clearPlan(); setPrompt(""); go("Dashboard"); });
          }}>{datasets.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select>
        </div>}
      </header>
      <main id="main">
        {error && <div className="notice error" role="alert">{error === "Failed to fetch" ? "Could not reach the analytics API. Check that the backend is running." : error}</div>}
        {notice && <div className="notice" role="status">{notice}</div>}
        {snapshot && snapshot.version < snapshot.current_version && <div className="notice archived">
          <Pill tone="gray">Archived v{snapshot.version}</Pill><button className="link" disabled={busy}
            onClick={() => openVersion(snapshot.current_version)}>Open current version v{snapshot.current_version}</button></div>}
        {!snapshot && <section className="card empty">
          <div className="file-icon">CSV</div><div><h2>{busy ? "Loading your workspace…" : "Add a dataset"}</h2>
            <p className="muted">Upload a CSV, Excel, or Parquet file to start profiling, or explore the platform with sample sales data.</p>
            <div className="actions"><button className="button primary" disabled={busy} onClick={actions.upload}>Upload Dataset</button>
              <button className="button" disabled={busy} onClick={() => void task(() => addDataset())}>Load Demo Dataset</button>
              {error && <button className="button" disabled={busy} onClick={() => void start()}>Reconnect</button>}</div></div>
        </section>}
        {snapshot && screen === "Dashboard" && <Dashboard snapshot={snapshot} events={events} actions={actions} />}
        {snapshot && screen === "Dataset" && <DatasetScreen key={key} snapshot={snapshot} busy={busy} task={task}
          pending={pending} openPlan={openPlan} propose={propose} review={currentPlan?.origin === "manual" ? review : null} />}
        {snapshot && screen === "Data Profile" && <ProfileScreen key={key} snapshot={snapshot} actions={actions} />}
        {snapshot && screen === "AI Analysis" && <AssistantScreen snapshot={snapshot} prompt={prompt} setPrompt={setPrompt}
          submit={submit} busy={busy} plan={plan?.origin !== "manual" ? plan : undefined}
          outcome={plan?.origin !== "manual" ? outcome : undefined} review={currentPlan?.origin !== "manual" ? review : null} go={go} />}
        {snapshot && screen === "History" && <HistoryScreen snapshot={snapshot} versions={versions} events={events}
          openVersion={openVersion} restoreVersion={restoreVersion} busy={busy} />}
        {snapshot && screen === "Settings" && <SettingsScreen key={key} snapshot={snapshot} task={task} busy={busy}
          refresh={() => load(snapshot.dataset_id, snapshot.version)} />}
      </main>
    </div>
    <dialog ref={modal} onClose={() => setUploadOpen(false)}>
      <h2>Upload New Dataset</h2><p className="muted">CSV, XLSX, or Parquet. Up to 100 MB.</p>
      {uploadOpen && <form onSubmit={upload}><label>Dataset file<input ref={file} type="file" accept=".csv,.xlsx,.parquet" required /></label>
        {error && <p className="text-red" role="alert">{error}</p>}
        <div className="actions"><button className="button primary" disabled={busy}>Upload Dataset</button>
          <button type="button" className="button" disabled={busy} onClick={() => setUploadOpen(false)}>Cancel</button></div></form>}
    </dialog>
  </div>;
}

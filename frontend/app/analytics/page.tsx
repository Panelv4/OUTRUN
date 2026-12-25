"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

function RetentionChart({ snapshot }: { snapshot: any }) {
  const rows: number[][] = snapshot?.metrics?.rows ?? [];
  if (!rows.length) {
    return <p className="text-sm text-slate-400">
      No curve yet — YouTube rows appear after the 24h pull
      (metrics: {Object.keys(snapshot?.metrics ?? {}).join(", ") || "—"},
      drop-offs: {(snapshot?.dropoff_events ?? []).length}).
    </p>;
  }
  const W = 520, H = 140;
  const pts = rows.map(([x, y], i) =>
    `${(Number(x) * W).toFixed(1)},${(H - Math.min(1, Number(y)) * H).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full rounded bg-black/30">
      <polyline points={pts} fill="none" stroke="#5eead4" strokeWidth="2" />
      {(snapshot.dropoff_events ?? []).map((d: any, i: number) => (
        <circle key={i} cx={Number(d.elapsed_ratio) * W} cy={H * 0.2 + i * 8}
          r="4" fill="#f87171" />
      ))}
    </svg>
  );
}

export default function AnalyticsPage() {
  const [snaps, setSnaps] = useState<any[]>([]);
  const [learnings, setLearnings] = useState<any[]>([]);
  const [msg, setMsg] = useState("");

  async function load() {
    const [s, l] = await Promise.allSettled([
      api("/api/analytics/retention?limit=50"), api("/api/analytics/learnings?limit=30"),
    ]);
    if (s.status === "fulfilled") setSnaps(s.value);
    if (l.status === "fulfilled") setLearnings(l.value);
  }
  useEffect(() => { load().catch((e) => setMsg(String(e))); }, []);

  async function pull(id: number) {
    try { await api(`/api/analytics/pull/${id}?age_hours=24`, { method: "POST" }); load(); }
    catch (e) { setMsg(String(e)); }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-black">Retention Analytics &amp; Learning Loop</h1>
      <p className="text-sm text-slate-400">
        Hourly beat pulls YouTube <code>audienceWatchRatio</code> curves + Instagram Insights at
        24h / 72h / 7d, detects exact drop-off timestamps, and rewrites future scripts
        (e.g. “42% drop in first 3s = weak hook → open with raw demo footage”).
      </p>
      {msg && <p className="card text-sm text-amber-200">{msg}</p>}

      <section className="grid gap-4 lg:grid-cols-2">
        {snaps.map((s) => (
          <article key={s.id} className="card space-y-2">
            <div className="flex items-center gap-2 text-sm">
              <span className="font-semibold">Content #{s.calendar_id}</span>
              <span className="badge bg-white/10">{s.platform} · {s.age_hours}h</span>
            </div>
            <RetentionChart snapshot={s} />
            <pre className="max-h-36 overflow-auto rounded bg-black/30 p-2 text-xs">
              {JSON.stringify(s.dropoff_events, null, 1)}
            </pre>
            <button className="btn-ghost" onClick={() => pull(s.calendar_id)}>Re-pull 24h</button>
          </article>
        ))}
        {snaps.length === 0 && <p className="text-sm text-slate-400">No retention snapshots yet — publish a Short/Reel first.</p>}
      </section>

      <section className="card">
        <h2 className="mb-3 font-semibold">content_learnings (vector store — injected into next scripts)</h2>
        <ul className="space-y-2 text-sm">
          {learnings.map((l) => (
            <li key={l.id} className="flex gap-2 border-b border-white/5 pb-2">
              <span className="badge bg-teal-500/20 text-teal-200">{Number(l.strength).toFixed(1)}</span>
              <span>{l.learning}</span>
            </li>
          ))}
          {learnings.length === 0 && <li className="text-slate-400">Learnings appear after the first retention pull.</li>}
        </ul>
      </section>
    </div>
  );
}

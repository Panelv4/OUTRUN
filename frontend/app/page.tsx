"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { KillSwitch, ModeToggle, useSettings } from "@/components/Controls";

export default function Overview() {
  const { settings, error, refresh } = useSettings();
  const [products, setProducts] = useState<any[]>([]);
  const [leads, setLeads] = useState<any[]>([]);
  const [content, setContent] = useState<any[]>([]);
  const [form, setForm] = useState({ name: "", source_url: "", repo_url: "", docs_path: "" });
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  async function load() {
    const [p, l, c] = await Promise.allSettled([
      api("/api/product"), api("/api/leads?limit=500"), api("/api/content?limit=500"),
    ]);
    if (p.status === "fulfilled") setProducts(p.value);
    if (l.status === "fulfilled") setLeads(l.value);
    if (c.status === "fulfilled") setContent(c.value);
  }
  useEffect(() => { load(); }, []);

  async function createAndAnalyze(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setMsg("");
    try {
      const created = await api<any>("/api/product", {
        method: "POST",
        body: JSON.stringify({
          name: form.name,
          source_url: form.source_url || null,
          repo_url: form.repo_url || null,
          docs_path: form.docs_path || null,
        }),
      });
      await api(`/api/product/${created.id}/analyze`, { method: "POST" });
      setMsg(`Product #${created.id} queued for analysis (analyzer → theme + GTM + ICP).`);
      load();
    } catch (err) { setMsg(`Error: ${err}`); }
    finally { setBusy(false); }
  }

  const interested = leads.filter((l) => ["interested", "qualified", "meeting"].includes(l.stage)).length;
  const published = content.filter((c) => c.status === "published").length;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-black">Autonomous Growth, Content &amp; M&amp;A Outreach</h1>
        <p className="text-sm text-slate-400">
          Give OUTRUN a product → it builds the brand theme, runs acquisition / white-label
          outreach, publishes Shorts/Reels, learns from retention, and handles replies 24/7.
        </p>
      </div>

      {error && <p className="card border-amber-400/40 text-sm text-amber-200">API offline? {error} — start it with <code>docker compose up api</code>.</p>}
      {settings && (
        <div className="grid gap-4 md:grid-cols-2">
          <ModeToggle settings={settings} onChange={refresh} />
          <KillSwitch paused={settings.paused} onChange={refresh} />
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-4">
        {[
          ["Products analysed", products.filter((p) => p.status === "ready").length],
          ["Leads in CRM", leads.length],
          ["High-intent leads", interested],
          ["Published pieces", published],
        ].map(([label, value]) => (
          <div key={label as string} className="card text-center">
            <div className="text-3xl font-black text-teal-300">{value}</div>
            <div className="text-xs text-slate-400">{label}</div>
          </div>
        ))}
      </div>

      <form onSubmit={createAndAnalyze} className="card space-y-3">
        <h2 className="font-semibold">1 · Add a product (repo / live URL / uploaded spec)</h2>
        <div className="grid gap-3 md:grid-cols-2">
          <input required className="input" placeholder="Product name" value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input className="input" placeholder="GitHub repo URL (https://github.com/o/r)"
            value={form.repo_url} onChange={(e) => setForm({ ...form, repo_url: e.target.value })} />
          <input className="input" placeholder="Live URL (https://yourproduct.com)"
            value={form.source_url} onChange={(e) => setForm({ ...form, source_url: e.target.value })} />
          <input className="input" placeholder="Docs path on server (uploads/spec.md)"
            value={form.docs_path} onChange={(e) => setForm({ ...form, docs_path: e.target.value })} />
        </div>
        <button className="btn" disabled={busy}>{busy ? "Submitting…" : "Analyze product →"}</button>
        {msg && <p className="text-sm text-teal-200">{msg}</p>}
      </form>

      <section className="card">
        <h2 className="mb-3 font-semibold">Products &amp; generated themes</h2>
        {products.length === 0 ? <p className="text-sm text-slate-400">None yet — add one above.</p> : (
          <ul className="space-y-2 text-sm">
            {products.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center gap-2 border-b border-white/5 pb-2">
                <span className="font-semibold">#{p.id} {p.name}</span>
                <span className="badge bg-white/10">{p.status}</span>
                {p.one_line_pitch && <span className="text-slate-300">{p.one_line_pitch}</span>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

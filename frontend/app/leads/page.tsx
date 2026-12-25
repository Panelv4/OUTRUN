"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

const STAGE_COLORS: Record<string, string> = {
  discovered: "bg-slate-500/30", researched: "bg-slate-500/30", queued: "bg-blue-500/30",
  contacted: "bg-indigo-500/30", follow_up_1: "bg-indigo-500/30", follow_up_2: "bg-violet-500/30",
  replied: "bg-amber-500/30", interested: "bg-teal-500/30", qualified: "bg-teal-400/40",
  meeting: "bg-emerald-500/30", negotiating: "bg-emerald-400/40", won: "bg-green-500/40",
  lost: "bg-red-500/30", unsubscribed: "bg-red-500/30", bounced: "bg-red-500/30",
};

export default function LeadsPage() {
  const [leads, setLeads] = useState<any[]>([]);
  const [drafts, setDrafts] = useState<Record<number, any>>({});
  const [form, setForm] = useState({ company: "", contact_name: "", email: "", x_handle: "", role: "", product_id: "", fit_reason: "" });
  const [msg, setMsg] = useState("");

  async function load() { setLeads(await api("/api/leads?limit=300")); }
  useEffect(() => { load().catch((e) => setMsg(String(e))); }, []);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    await api("/api/leads", {
      method: "POST",
      body: JSON.stringify({
        ...form, x_handle: form.x_handle.replace("@", "") || null,
        product_id: form.product_id ? Number(form.product_id) : null,
        email: form.email || null,
      }),
    });
    load();
  }

  async function draftFor(lead: any) {
    const d = await api<any>(`/api/leads/${lead.id}/draft?channel=${lead.email ? "email" : "x"}`,
      { method: "POST" });
    setDrafts((s) => ({ ...s, [lead.id]: d }));
  }

  async function sendFor(lead: any) {
    const d = drafts[lead.id];
    if (!d) return;
    const r = await api<any>(`/api/leads/${lead.id}/send?queue_id=${d.id}`, { method: "POST" });
    setMsg(`Lead ${lead.id}: ${r.result} (blocked until mode = full_autopilot & not paused)`);
    load();
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-black">M&amp;A / White-Label Lead CRM</h1>
      <p className="text-sm text-slate-400">
        Each prospect gets a hyper-personalized Acquisition + White-Label pitch, Day 3/7/14
        follow-ups, and instant halt on reply. Sends obey Redis rate limits (12/hr, 3/domain/day).
      </p>
      {msg && <p className="card text-sm text-teal-200">{msg}</p>}

      <form onSubmit={add} className="card grid gap-3 md:grid-cols-3">
        <input required className="input" placeholder="Company *" value={form.company} onChange={(e) => setForm({ ...form, company: e.target.value })} />
        <input className="input" placeholder="Contact name" value={form.contact_name} onChange={(e) => setForm({ ...form, contact_name: e.target.value })} />
        <input className="input" placeholder="Role (VP Eng / Head of Corp Dev…)" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} />
        <input className="input" placeholder="Email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
        <input className="input" placeholder="X handle (@…)" value={form.x_handle} onChange={(e) => setForm({ ...form, x_handle: e.target.value })} />
        <input className="input" placeholder="Product ID" value={form.product_id} onChange={(e) => setForm({ ...form, product_id: e.target.value })} />
        <input className="input md:col-span-2" placeholder="Fit reason (why this buyer?)" value={form.fit_reason} onChange={(e) => setForm({ ...form, fit_reason: e.target.value })} />
        <button className="btn">Add lead</button>
      </form>

      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-slate-400">
            <tr><th className="py-2 pr-3">Company / contact</th><th className="pr-3">Role</th>
              <th className="pr-3">Channel</th><th className="pr-3">Score</th><th className="pr-3">Stage</th><th>Outreach</th></tr>
          </thead>
          <tbody>
            {leads.map((l) => (
              <tr key={l.id} className="border-t border-white/5 align-top">
                <td className="py-2 pr-3">
                  <div className="font-semibold">{l.company}</div>
                  <div className="text-xs text-slate-400">{l.contact_name} · {l.email || (l.x_handle ? "@" + l.x_handle : "—")}</div>
                  {l.fit_reason && <div className="text-xs text-slate-500">{l.fit_reason}</div>}
                </td>
                <td className="pr-3">{l.role || "—"}</td>
                <td className="pr-3">{l.email ? "Email" : "X"}</td>
                <td className="pr-3">{Number(l.score).toFixed(2)}</td>
                <td className="pr-3"><span className={`badge ${STAGE_COLORS[l.stage] ?? "bg-white/10"}`}>{l.stage}</span></td>
                <td>
                  <div className="flex gap-2">
                    <button className="btn-ghost" onClick={() => draftFor(l)}>Draft pitch</button>
                    <button className="btn" disabled={!drafts[l.id]} onClick={() => sendFor(l)}>Send</button>
                  </div>
                  {drafts[l.id] && (
                    <pre className="mt-2 max-w-md whitespace-pre-wrap rounded bg-black/40 p-2 text-xs">
                      {drafts[l.id].subject ? `Subject: ${drafts[l.id].subject}\n` : ""}{drafts[l.id].body}
                    </pre>
                  )}
                </td>
              </tr>
            ))}
            {leads.length === 0 && <tr><td colSpan={6} className="py-4 text-slate-400">No leads yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}

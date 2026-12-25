"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

const KINDS = ["yt_short", "ig_reel", "vertical_video", "x_post", "x_thread", "ig_carousel"];

export default function ContentPage() {
  const [items, setItems] = useState<any[]>([]);
  const [form, setForm] = useState({ product_id: "1", kind: "yt_short", topic_hint: "" });
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState("");

  async function load() { setItems(await api("/api/content?limit=200")); }
  useEffect(() => { load().catch((e) => setMsg(String(e))); }, []);

  async function generate(e: React.FormEvent) {
    e.preventDefault();
    setBusy("generate");
    try {
      await api("/api/content/generate", {
        method: "POST",
        body: JSON.stringify({ product_id: Number(form.product_id), kind: form.kind,
                               topic_hint: form.topic_hint || null }),
      });
      setMsg("Script generated with top retention learnings injected.");
      load();
    } catch (err) { setMsg(`Error: ${err}`); } finally { setBusy(""); }
  }

  async function act(id: number, verb: string) {
    setBusy(`${verb}-${id}`);
    try {
      await api(`/api/content/${id}/${verb}`, { method: "POST" });
      setMsg(`${verb}(${id}) done — ${verb === "publish" ? "needs mode ≠ draft_only" : ""}`);
      load();
    } catch (err) { setMsg(`Error: ${err}`); } finally { setBusy(""); }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-black">Content Engine &amp; Calendar</h1>
      <p className="text-sm text-slate-400">
        Script → TTS voiceover → captions (Whisper) → 9:16 ffmpeg render → publish to
        YouTube Shorts / IG Reels / X. Retention learnings from Analytics are injected into
        every new script automatically.
      </p>
      {msg && <p className="card text-sm text-teal-200">{msg}</p>}

      <form onSubmit={generate} className="card flex flex-wrap gap-3">
        <input className="input max-w-[140px]" placeholder="Product ID" value={form.product_id}
          onChange={(e) => setForm({ ...form, product_id: e.target.value })} />
        <select className="input max-w-[180px]" value={form.kind}
          onChange={(e) => setForm({ ...form, kind: e.target.value })}>
          {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <input className="input flex-1" placeholder="Topic hint (optional) — e.g. live demo of X"
          value={form.topic_hint} onChange={(e) => setForm({ ...form, topic_hint: e.target.value })} />
        <button className="btn" disabled={busy === "generate"}>
          {busy === "generate" ? "Scripting…" : "Generate script"}
        </button>
      </form>

      <div className="grid gap-4 md:grid-cols-2">
        {items.map((c) => (
          <article key={c.id} className="card space-y-2">
            <div className="flex items-center gap-2">
              <span className="font-semibold">#{c.id} {c.title}</span>
              <span className="badge bg-white/10">{c.kind}</span>
              <span className="badge bg-teal-500/20 text-teal-200">{c.status}</span>
            </div>
            {c.hook && <p className="text-sm text-slate-300">Hook: “{c.hook}”</p>}
            {c.caption && <p className="text-xs text-slate-400">{c.caption}</p>}
            <p className="text-xs text-slate-500">
              {(c.hashtags || []).join(" ")} · learnings used: {(c.learnings_used || []).join(", ") || "none"}
              {c.platform_post_id ? ` · posted: ${c.platform_post_id}` : ""}
              {c.error ? ` · ⚠ ${c.error}` : ""}
            </p>
            <div className="flex gap-2">
              <button className="btn-ghost" disabled={!!busy} onClick={() => act(c.id, "render")}>Render 9:16</button>
              <button className="btn-ghost" disabled={!!busy} onClick={() => act(c.id, "approve")}>Approve → schedule</button>
              <button className="btn" disabled={!!busy || c.status === "published"} onClick={() => act(c.id, "publish")}>Publish</button>
            </div>
          </article>
        ))}
        {items.length === 0 && <p className="text-sm text-slate-400">No content yet — generate a script above.</p>}
      </div>
    </div>
  );
}

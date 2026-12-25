"use client";
import { useEffect, useState } from "react";
import { api, type Settings } from "@/lib/api";

export function useSettings() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState("");
  const refresh = () =>
    api<Settings>("/api/settings")
      .then(setSettings)
      .catch((e) => setError(String(e)));
  useEffect(() => { refresh(); }, []);
  return { settings, error, refresh, setSettings };
}

export function ModeToggle({ settings, onChange }: { settings: Settings; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  async function setMode(mode: string) {
    if (mode === "full_autopilot" &&
        !confirm("Full Autopilot sends outreach, publishes content, and auto-replies 24/7. Continue?"))
      return;
    setBusy(true);
    try {
      await api("/api/settings/mode", { method: "PUT", body: JSON.stringify({ autopilot_mode: mode }) });
      onChange();
    } finally { setBusy(false); }
  }
  return (
    <div className="card">
      <h3 className="mb-1 font-semibold">Autopilot mode</h3>
      <p className="mb-3 text-xs text-slate-400">
        draft_only = nothing sends · auto_content_only = posts publish, no outreach ·
        full_autopilot = outreach + replies too. Default on first boot: draft_only.
      </p>
      <div className="flex flex-wrap gap-2">
        {settings.modes.map((m) => (
          <button key={m} disabled={busy} onClick={() => setMode(m)}
            className={settings.autopilot_mode === m ? "btn" : "btn-ghost"}>
            {m}
          </button>
        ))}
      </div>
    </div>
  );
}

export function KillSwitch({ paused, onChange }: { paused: boolean; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  async function toggle() {
    if (!paused && !confirm("Engage KILL SWITCH? All outbound sending & publishing halts immediately."))
      return;
    setBusy(true);
    try {
      await api(paused ? "/api/resume" : "/api/pause", { method: "POST" });
      onChange();
    } finally { setBusy(false); }
  }
  return (
    <div className={`card ${paused ? "border-red-400/60 bg-red-500/10" : ""}`}>
      <h3 className="mb-1 font-semibold">{paused ? "⛔ PAUSED — kill switch engaged" : "Kill switch"}</h3>
      <p className="mb-3 text-xs text-slate-400">
        One click (or POST /api/pause) halts every worker&apos;s outbound sends and publishes.
      </p>
      <button disabled={busy} onClick={toggle}
        className={paused ? "btn" : "rounded-lg bg-red-500 px-3 py-2 text-sm font-semibold text-white hover:bg-red-400"}>
        {paused ? "Resume OUTRUN" : "⏻ Pause everything"}
      </button>
    </div>
  );
}

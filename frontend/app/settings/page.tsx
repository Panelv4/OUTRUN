"use client";
import { useEffect, useState } from "react";
import { api, apiUrl } from "@/lib/api";
import { KillSwitch, ModeToggle, useSettings } from "@/components/Controls";

const PROVIDERS = [
  ["gmail", "Gmail", "Send + read replies (OAuth, offline access)"],
  ["x", "X (Twitter)", "Posts, mentions, DMs (OAuth 2.0 + PKCE)"],
  ["youtube", "YouTube", "Shorts upload + Analytics retention curves"],
  ["instagram", "Instagram", "Reels post + Insights (Business/Creator acct)"],
] as const;

export default function SettingsPage() {
  const { settings, refresh } = useSettings();
  const [status, setStatus] = useState<Record<string, any>>({});

  async function loadStatus() {
    try { setStatus(await api("/api/oauth/status")); } catch { /* api offline */ }
  }
  useEffect(() => { loadStatus(); }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-black">Settings</h1>
      {settings && (
        <div className="grid gap-4 md:grid-cols-2">
          <ModeToggle settings={settings} onChange={refresh} />
          <KillSwitch paused={settings.paused} onChange={refresh} />
        </div>
      )}

      <section className="card space-y-3">
        <h2 className="font-semibold">Connect accounts (OAuth 2.0)</h2>
        <p className="text-xs text-slate-400">
          Tokens are Fernet-encrypted at rest and auto-refreshed. Redirect URIs must match
          exactly what you registered in each provider console — see README.
        </p>
        {PROVIDERS.map(([key, label, desc]) => (
          <div key={key} className="flex flex-wrap items-center justify-between gap-3 border-b border-white/5 pb-3">
            <div>
              <div className="font-semibold">{label}
                <span className={`badge ml-2 ${status[key]?.connected ? "bg-emerald-500/30 text-emerald-200" : "bg-white/10 text-slate-300"}`}>
                  {status[key]?.connected ? "connected" : "not connected"}
                </span>
              </div>
              <div className="text-xs text-slate-400">{desc}</div>
            </div>
            <a className="btn" href={apiUrl(`/api/oauth/${key}/authorize`)}>Connect {label}</a>
          </div>
        ))}
      </section>

      {settings && (
        <section className="card">
          <h2 className="mb-2 font-semibold">Enforced limits</h2>
          <pre className="text-xs text-slate-300">{JSON.stringify(settings.rate_limits, null, 2)}</pre>
          <p className="mt-2 text-xs text-slate-500">
            Follow-ups: Day {settings.follow_up_days.join(" / ")} · Retention pulls at{" "}
            {settings.retention_pull_hours.join("h, ")}h · Kill switch: POST /api/pause
          </p>
        </section>
      )}
    </div>
  );
}

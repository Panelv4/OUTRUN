"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  ["/", "Overview"],
  ["/leads", "Leads CRM"],
  ["/content", "Content"],
  ["/analytics", "Retention"],
  ["/settings", "Settings"],
] as const;

export default function Nav() {
  const path = usePathname();
  return (
    <header className="sticky top-0 z-10 border-b border-white/10 bg-brand/90 backdrop-blur">
      <div className="mx-auto flex max-w-6xl items-center gap-6 px-4 py-3">
        <Link href="/" className="text-lg font-black tracking-tight">
          OUT<span className="text-teal-300">RUN</span>
        </Link>
        <nav className="flex gap-1 text-sm">
          {LINKS.map(([href, label]) => (
            <Link
              key={href}
              href={href}
              className={`rounded-lg px-3 py-1.5 ${
                path === href ? "bg-white/10 font-semibold" : "text-slate-300 hover:bg-white/5"
              }`}
            >
              {label}
            </Link>
          ))}
        </nav>
      </div>
    </header>
  );
}

import type { Metadata } from "next";
import "./globals.css";
import Nav from "@/components/Nav";

export const metadata: Metadata = {
  title: "OUTRUN — Autonomous Growth & M&A Outreach",
  description: "24/7 autonomous content, retention learning, and acquisition/white-label outreach.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Nav />
        <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
        <footer className="mx-auto max-w-6xl px-4 pb-8 text-xs text-slate-500">
          OUTRUN · draft_only by default · every claim grounded in product_profile.json · never double-posts
        </footer>
      </body>
    </html>
  );
}

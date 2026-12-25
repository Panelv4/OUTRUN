"""CLI lead importer:  python -m scripts.import_leads leads.csv [product_id]

CSV columns: company,contact_name,email,x_handle,role,fit_reason,score
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from app.db import session_scope
from app.models import Lead


async def main(csv_path: str, product_id: int | None) -> None:
    import csv as csv_mod
    async with session_scope() as s:
        n = 0
        with open(csv_path, newline="") as f:
            for r in csv_mod.DictReader(f):
                if not (r.get("company") or "").strip():
                    continue
                s.add(Lead(
                    company=r["company"].strip(), product_id=product_id,
                    contact_name=(r.get("contact_name") or "").strip() or None,
                    email=(r.get("email") or "").strip().lower() or None,
                    x_handle=(r.get("x_handle") or "").strip().lstrip("@") or None,
                    role=(r.get("role") or "").strip() or None,
                    fit_reason=(r.get("fit_reason") or "").strip() or None,
                    score=float(r.get("score") or 0), source="cli-import"))
                n += 1
        await s.commit()
    print(f"Imported {n} leads from {csv_path}")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "leads.csv"
    pid = int(sys.argv[2]) if len(sys.argv) > 2 else None
    asyncio.run(main(str(Path(path)), pid))

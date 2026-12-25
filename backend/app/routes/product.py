"""Product intake + analyzer endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Product

router = APIRouter(prefix="/api/product", tags=["product"])


class ProductCreate(BaseModel):
    name: str
    source_url: str | None = None     # live URL
    repo_url: str | None = None       # https://github.com/owner/repo
    docs_path: str | None = None      # path under /home/user (uploaded spec)


@router.post("", status_code=201)
async def create_product(payload: ProductCreate,
                         session: AsyncSession = Depends(get_session)):
    if not any([payload.source_url, payload.repo_url, payload.docs_path]):
        raise HTTPException(422, "Provide source_url, repo_url, or docs_path.")
    row = Product(name=payload.name, source_url=payload.source_url,
                  repo_url=payload.repo_url, docs_path=payload.docs_path)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _serialize(row)


@router.get("")
async def list_products(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(
        select(Product).order_by(Product.id.desc()))).scalars().all()
    return [_serialize(r) for r in rows]


@router.get("/{product_id}")
async def get_product(product_id: int,
                      session: AsyncSession = Depends(get_session)):
    row = await session.get(Product, product_id)
    if not row:
        raise HTTPException(404, "Product not found")
    return _serialize(row, full=True)


@router.post("/{product_id}/analyze")
async def analyze(product_id: int,
                  session: AsyncSession = Depends(get_session)):
    """Kick off analyzer. Uses Celery when available, else inline background."""
    row = await session.get(Product, product_id)
    if not row:
        raise HTTPException(404, "Product not found")
    try:
        from app.workers.tasks import analyze_product_task
        task = analyze_product_task.delay(product_id)
        return {"product_id": product_id, "task_id": task.id, "status": "queued"}
    except Exception:
        # Queue unavailable (local dev without workers) → run inline.
        from app.modules.analyzer import analyze_product
        profile = await analyze_product(session, product_id)
        return {"product_id": product_id, "status": "ready", "profile": profile}


def _serialize(r: Product, full: bool = False) -> dict:
    out = {
        "id": r.id, "name": r.name, "source_url": r.source_url,
        "repo_url": r.repo_url, "docs_path": r.docs_path,
        "status": r.status, "one_line_pitch": r.one_line_pitch,
        "created_at": r.created_at, "updated_at": r.updated_at,
    }
    if full:
        out["profile"] = r.profile_json
    return out

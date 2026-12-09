"""REST CRUD for saved transcriptions."""
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Transcription
from ..schemas import (
    BulkDeleteRequest,
    BulkDeleteResult,
    TranscriptionCreate,
    TranscriptionOut,
    TranscriptionPage,
    TranscriptionUpdate,
)

router = APIRouter(prefix="/api/transcriptions", tags=["transcriptions"])


def _get_or_404(db: Session, transcription_id: int) -> Transcription:
    row = db.get(Transcription, transcription_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transcription not found")
    return row


@router.get("", response_model=TranscriptionPage)
def list_transcriptions(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    q: str | None = Query(None, max_length=200, description="Search in text (case-insensitive)"),
    db: Session = Depends(get_db),
):
    query = select(Transcription)
    if q and q.strip():
        query = query.where(Transcription.text.ilike(f"%{q.strip()}%"))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Transcription.created_at.desc(), Transcription.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return TranscriptionPage(items=rows, total=total, page=page, page_size=page_size)


@router.get("/{transcription_id}", response_model=TranscriptionOut)
def get_transcription(transcription_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, transcription_id)


@router.post("", response_model=TranscriptionOut, status_code=status.HTTP_201_CREATED)
def create_transcription(body: TranscriptionCreate, db: Session = Depends(get_db)):
    row = Transcription(**body.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.put("/{transcription_id}", response_model=TranscriptionOut)
def update_transcription(transcription_id: int, body: TranscriptionUpdate, db: Session = Depends(get_db)):
    row = _get_or_404(db, transcription_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("text") is None:
        changes.pop("text", None)  # text can never be cleared
    for field, value in changes.items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/{transcription_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transcription(transcription_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, transcription_id)
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/bulk-delete", response_model=BulkDeleteResult)
def bulk_delete(body: BulkDeleteRequest, db: Session = Depends(get_db)):
    result = db.execute(delete(Transcription).where(Transcription.id.in_(body.ids)))
    db.commit()
    return BulkDeleteResult(deleted=result.rowcount or 0)

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import date
from pydantic import BaseModel
from database import get_db
from models.uf_value import UFValue
from auth.jwt_handler import get_current_user, require_super_admin
from models.user import User
from services.indicators_sync import sync_or_502

router = APIRouter()


@router.get("/")
def list_uf_values(limit: int = 60, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(UFValue).order_by(UFValue.date.desc()).limit(limit).all()


@router.get("/for-date")
def get_uf_for_date(query_date: date, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Returns the UF value for a given date (exact or nearest previous)."""
    row = db.query(UFValue).filter(UFValue.date <= query_date).order_by(UFValue.date.desc()).first()
    if row:
        return {"date": str(row.date), "value": float(row.value)}
    raise HTTPException(status_code=404, detail="No hay valores de UF para esa fecha")


class UFValueCreate(BaseModel):
    date: date
    value: float
    source: str = "manual"


@router.post("/", status_code=201)
def create_uf_value(data: UFValueCreate, db: Session = Depends(get_db), current_user: User = Depends(require_super_admin)):
    existing = db.query(UFValue).filter(UFValue.date == data.date).first()
    if existing:
        existing.value = data.value
        existing.source = data.source
        db.commit()
        db.refresh(existing)
        return existing
    row = UFValue(date=data.date, value=data.value, source=data.source)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/{uf_id}")
def delete_uf_value(uf_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_super_admin)):
    row = db.query(UFValue).filter(UFValue.id == uf_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="No encontrado")
    db.delete(row)
    db.commit()
    return {"message": "Eliminado"}


@router.post("/sync-historical")
@router.post("/seed")
def sync_uf_values(current_user: User = Depends(require_super_admin)):
    """Descarga los valores publicados por el SII desde 2022."""
    return sync_or_502()

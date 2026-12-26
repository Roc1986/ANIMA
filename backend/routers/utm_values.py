from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import date
from pydantic import BaseModel
from database import get_db
from models.utm_value import UTMValue
from auth.jwt_handler import get_current_user, require_super_admin
from models.user import User
from services.indicators_sync import sync_or_502

router = APIRouter()


@router.get("/")
def list_utm_values(limit: int = 60, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(UTMValue).order_by(UTMValue.date.desc()).limit(limit).all()


@router.get("/for-date")
def get_utm_for_date(query_date: date, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Returns the UTM value for a given date (exact or nearest previous)."""
    row = db.query(UTMValue).filter(UTMValue.date <= query_date).order_by(UTMValue.date.desc()).first()
    if row:
        return {"date": str(row.date), "value": float(row.value)}
    raise HTTPException(status_code=404, detail="No hay valores de UTM para esa fecha")


class UTMValueCreate(BaseModel):
    date: date
    value: float
    source: str = "manual"


@router.post("/", status_code=201)
def create_utm_value(data: UTMValueCreate, db: Session = Depends(get_db), current_user: User = Depends(require_super_admin)):
    existing = db.query(UTMValue).filter(UTMValue.date == data.date).first()
    if existing:
        existing.value = data.value
        existing.source = data.source
        db.commit()
        db.refresh(existing)
        return existing
    row = UTMValue(date=data.date, value=data.value, source=data.source)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/{utm_id}")
def delete_utm_value(utm_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_super_admin)):
    row = db.query(UTMValue).filter(UTMValue.id == utm_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="No encontrado")
    db.delete(row)
    db.commit()
    return {"message": "Eliminado"}


@router.post("/sync-historical")
@router.post("/seed")
def sync_utm_values(current_user: User = Depends(require_super_admin)):
    """Descarga los valores publicados por el SII desde 2022."""
    return sync_or_502()

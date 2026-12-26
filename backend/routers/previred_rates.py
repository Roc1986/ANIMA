"""Tasas mensuales de Previred: las ve cualquier usuario y las carga el super administrador."""
from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from auth.jwt_handler import get_current_user, require_super_admin
from database import get_db
from models.previred_rate import PreviredRate
from models.user import User
from services.indicators import today_chile
from services.previred_rates import OFICIALES, Tasas, sync_legal_params, tasas_periodo

router = APIRouter()


@router.get("/")
def list_rates(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    propias = {(r.year, r.month) for r in db.query(PreviredRate).all()}
    hoy = today_chile()
    return {
        "meses": [{**tasas_periodo(db, y, m).model_dump(), "editada": (y, m) in propias}
                  for y, m in sorted(propias | set(OFICIALES), reverse=True)],
        "aviso": tasas_periodo(db, hoy.year, hoy.month).aviso,
    }


@router.put("/{year}/{month}")
def save_rates(
    data: Tasas,
    year: int = Path(ge=2025, le=2100),
    month: int = Path(ge=1, le=12),
    db: Session = Depends(get_db),
    _: User = Depends(require_super_admin),
):
    row = db.query(PreviredRate).filter_by(year=year, month=month).first()
    if not row:
        row = PreviredRate(year=year, month=month)
        db.add(row)
    row.data = data.model_dump()
    db.commit()
    sync_legal_params(db)
    return tasas_periodo(db, year, month)


@router.delete("/{year}/{month}")
def delete_rates(year: int, month: int, db: Session = Depends(get_db), _: User = Depends(require_super_admin)):
    """Quita lo ingresado a mano; en 2026 vuelven los valores incluidos en la aplicación."""
    if not db.query(PreviredRate).filter_by(year=year, month=month).delete():
        raise HTTPException(status_code=404, detail="No hay tasas ingresadas para ese mes")
    db.commit()
    sync_legal_params(db)
    return {"message": "Eliminadas"}

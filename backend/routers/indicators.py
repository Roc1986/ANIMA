"""UF y UTM vigentes, con su fuente y la fecha de la última actualización."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from auth.jwt_handler import get_current_user
from database import get_db
from models.indicator_sync import IndicatorSync
from models.user import User
from services import indicators
from services.previred_rates import imm_for_period, tasas_periodo

router = APIRouter()


def _read(getter, *args) -> dict:
    try:
        row = getter(*args)
    except HTTPException as e:
        return {"value": None, "date": None, "source": None, "error": e.detail}
    return {"value": float(row.value), "date": str(row.date), "source": row.source, "error": None}


@router.get("/current")
def current(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    result = {
        "uf": _read(indicators.uf_row_today, db),
        "utm": _read(indicators.utm_row_today, db),
    }
    for code, data in result.items():
        state = db.get(IndicatorSync, code.upper())
        data["last_success_at"] = state.last_success_at if state else None
        # El detalle técnico del error queda en el registro; aquí basta saber que falló.
        data["last_attempt_failed"] = bool(state and state.last_attempt_at != state.last_success_at)
    hoy = indicators.today_chile()
    tasas = tasas_periodo(db, hoy.year, hoy.month)
    return {**result, "imm": imm_for_period(db, hoy.year, hoy.month), "tope_afp_uf": tasas.tope_afp_uf,
            "tope_afc_uf": tasas.tope_afc_uf, "aviso_tasas": tasas.aviso}


@router.get("/period")
def period(
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Valores con que se calculará la nómina de ese período."""
    return {
        "uf": _read(indicators.uf_row_for_period, db, year, month),
        "utm": _read(indicators.utm_row_for_period, db, year, month),
        "imm": imm_for_period(db, year, month),
        "aviso_tasas": tasas_periodo(db, year, month).aviso,
    }

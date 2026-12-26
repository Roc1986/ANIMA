"""Valores de UF y UTM que usan los cálculos. Nunca devuelve un valor supuesto: si falta, avisa."""
import calendar
from datetime import date, datetime

import pytz
from fastapi import HTTPException
from sqlalchemy.orm import Session

from models.uf_value import UFValue
from models.utm_value import UTMValue


def today_chile() -> date:
    return datetime.now(pytz.timezone("America/Santiago")).date()


def _missing(name: str, day: date) -> HTTPException:
    today = today_chile()
    # Desde el día 10 la UF de todo el mes ya debería estar: si falta, es que no se descargó.
    already_published = day <= today or (
        name == "UF" and (day.year, day.month) == (today.year, today.month) and today.day >= 10)
    if not already_published:
        detail = f"Aún no está disponible la {name} del {day:%d/%m/%Y}."
        if name == "UF":
            detail += " La UF de fin de mes suele publicarse cerca del día 9."
    else:
        detail = (f"Falta la {name} del {day:%d/%m/%Y}. "
                  "Pida al super administrador que sincronice los indicadores.")
    return HTTPException(status_code=409, detail=detail)


def _exact(db: Session, model, name: str, day: date):
    row = db.query(model).filter(model.date == day).first()
    if not row:
        raise _missing(name, day)
    return row


def uf_row_for_period(db: Session, year: int, month: int) -> UFValue:
    """UF del último día del mes (criterio Previred)."""
    return _exact(db, UFValue, "UF", date(year, month, calendar.monthrange(year, month)[1]))


def utm_row_for_period(db: Session, year: int, month: int) -> UTMValue:
    return _exact(db, UTMValue, "UTM", date(year, month, 1))


def uf_row_today(db: Session) -> UFValue:
    return _exact(db, UFValue, "UF", today_chile())


def utm_row_today(db: Session) -> UTMValue:
    return _exact(db, UTMValue, "UTM", today_chile().replace(day=1))


def latest_uf_in_month(db: Session, ref: date) -> float:
    """Última UF publicada del mes de `ref`; sirve antes de que se conozca la de fin de mes."""
    last = ref.replace(day=calendar.monthrange(ref.year, ref.month)[1])
    row = db.query(UFValue).filter(
        UFValue.date >= ref.replace(day=1), UFValue.date <= last,
    ).order_by(UFValue.date.desc()).first()
    if not row:
        raise _missing("UF", last)
    return float(row.value)

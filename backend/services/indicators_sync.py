"""
Descarga UF (diaria) y UTM (mensual) desde el SII, con mindicador.cl como respaldo.

El SII solo publica páginas HTML, así que los datos se validan antes de guardarlos: si cambia
el formato es preferible fallar y avisar que calcular sueldos con un valor mal leído.
"""
import calendar
import logging
import threading
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from database import SessionLocal
from models.indicator_sync import IndicatorSync
from models.legal_params import LegalParamAudit, LegalParameter
from models.uf_value import UFValue
from models.utm_value import UTMValue
from services.indicators import today_chile

logger = logging.getLogger(__name__)

SII_URL = "https://www.sii.cl/valores_y_fechas/{code}/{code}{year}.htm"
MINDICADOR_URL = "https://mindicador.cl/api/{code}/{year}"
SOURCE_SII = "SII"
SOURCE_BACKUP = "mindicador.cl"
HISTORY_FROM_YEAR = 2022

MODELS = {"UF": UFValue, "UTM": UTMValue}
DESCRIPTIONS = {"UF": "Unidad de Fomento", "UTM": "Unidad Tributaria Mensual"}
RANGES = {"UF": (20_000, 200_000), "UTM": (30_000, 400_000)}
MAX_STEP = {"UF": 0.005, "UTM": 0.05}  # variación máxima creíble entre valores consecutivos
MONTHS_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre"]

_lock = threading.Lock()


class IndicatorError(Exception):
    pass


# ─── Lectura ────────────────────────────────────────────────────────────────────

class _TableParser(HTMLParser):
    """Extrae las filas de la tabla con id="table_export"."""

    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._inside = False
        self._cell = False

    def handle_starttag(self, tag, attrs):
        if tag == "table" and dict(attrs).get("id") == "table_export":
            self._inside = True
        elif self._inside and tag == "tr":
            self.rows.append([])
        elif self._inside and tag in ("td", "th") and self.rows:
            self.rows[-1].append("")
            self._cell = True

    def handle_endtag(self, tag):
        if tag == "table":
            self._inside = False
        elif tag in ("td", "th"):
            self._cell = False

    def handle_data(self, data):
        if self._inside and self._cell:
            self.rows[-1][-1] += data.strip()


def _table(html: str) -> list[list[str]]:
    parser = _TableParser()
    parser.feed(html)
    if not parser.rows:
        raise IndicatorError("la página no contiene la tabla esperada")
    return parser.rows


def _number(text: str) -> float:
    """'41.678,50' → 41678.5"""
    return float(text.replace(".", "").replace(",", "."))


def parse_sii_uf(html: str, year: int) -> dict[date, float]:
    values = {}
    for row in _table(html):
        if len(row) != 13 or not row[0].isdigit():
            continue
        for month, text in enumerate(row[1:], start=1):
            if text:
                values[date(year, month, int(row[0]))] = _number(text)
    return values


def parse_sii_utm(html: str, year: int) -> dict[date, float]:
    rows = _table(html)
    if rows[0][:2] != [str(year), "UTM (1)"]:
        raise IndicatorError("la tabla de UTM no tiene el encabezado esperado")
    return {
        date(year, MONTHS_ES.index(row[0].lower()) + 1, 1): _number(row[1])
        for row in rows
        if len(row) > 1 and row[0].lower() in MONTHS_ES and row[1]
    }


def _validate(code: str, year: int, values: dict[date, float]) -> dict[date, float]:
    if not values:
        raise IndicatorError(f"sin valores para {year}")
    days = sorted(values)
    low, high = RANGES[code]
    previous = None
    expected = date(year, 1, 1)
    for day in days:
        value = values[day]
        if day != expected:
            raise IndicatorError(f"falta el valor del {expected:%d/%m/%Y}")
        if not low <= value <= high:
            raise IndicatorError(f"valor fuera de rango el {day:%d/%m/%Y}: {value}")
        if previous and abs(value / previous - 1) > MAX_STEP[code]:
            raise IndicatorError(f"variación no creíble el {day:%d/%m/%Y}: {previous} → {value}")
        previous = value
        step = 1 if code == "UF" else calendar.monthrange(day.year, day.month)[1]
        expected = day + timedelta(days=step)
    return values


def _get(url: str) -> httpx.Response:
    response = httpx.get(url, timeout=20, follow_redirects=True)
    response.raise_for_status()
    return response


def fetch_sii(code: str, year: int) -> dict[date, float]:
    html = _get(SII_URL.format(code=code.lower(), year=year)).content.decode("utf-8")
    parse = parse_sii_uf if code == "UF" else parse_sii_utm
    return _validate(code, year, parse(html, year))


def fetch_backup(code: str, year: int) -> dict[date, float]:
    serie = _get(MINDICADOR_URL.format(code=code.lower(), year=year)).json()["serie"]
    values = {}
    for item in serie:
        day = date.fromisoformat(item["fecha"][:10])
        values[day if code == "UF" else day.replace(day=1)] = float(item["valor"])
    return _validate(code, year, values)


# ─── Guardado ───────────────────────────────────────────────────────────────────

def _store(db: Session, code: str, values: dict[date, float], source: str) -> None:
    model = MODELS[code]
    existing = {r.date: r for r in db.query(model).filter(model.date.in_(list(values)))}
    for day, value in values.items():
        row = existing.get(day)
        if row is None:
            db.add(model(date=day, value=value, source=source))
        elif source == SOURCE_SII or row.source != SOURCE_SII:  # el respaldo no pisa al SII
            row.value = value
            row.source = source


def _year_is_complete(db: Session, code: str, year: int) -> bool:
    model = MODELS[code]
    count = db.query(model).filter(
        model.date >= date(year, 1, 1), model.date <= date(year, 12, 31), model.source == SOURCE_SII,
    ).count()
    expected = 12 if code == "UTM" else 365 + calendar.isleap(year)
    return count == expected


def _update_global_param(db: Session, code: str) -> None:
    """Deja el parámetro global (IA Legal, simulador) en el valor vigente hoy."""
    model = MODELS[code]
    today = today_chile()
    row = db.query(model).filter(model.date <= today).order_by(model.date.desc()).first()
    if not row:
        return
    param = db.query(LegalParameter).filter(
        LegalParameter.key == code,
        LegalParameter.company_id == None,  # noqa: E711
        LegalParameter.is_active == True,  # noqa: E712
    ).first()
    if not param:
        db.add(LegalParameter(
            key=code, value=row.value, description=DESCRIPTIONS[code], unit="CLP",
            source=row.source, effective_date=row.date, is_active=True, company_id=None,
        ))
        return
    if abs(float(param.value) - float(row.value)) >= 0.01:
        db.add(LegalParamAudit(
            parameter_key=code, old_value=param.value, new_value=row.value,
            change_reason=f"Actualización automática desde {row.source}", ai_proposed=False,
        ))
        param.value = row.value
    param.source = row.source
    param.effective_date = row.date


def _sync_year(db: Session, code: str, year: int) -> tuple[str | None, str | None]:
    """Devuelve (fuente usada, error)."""
    errors = []
    for source, fetch in ((SOURCE_SII, fetch_sii), (SOURCE_BACKUP, fetch_backup)):
        try:
            values = fetch(code, year)
        except Exception as e:  # red, HTTP o formato: se intenta con la fuente siguiente
            logger.warning("%s %s desde %s: %s", code, year, source, e)
            errors.append(f"{source}: {e}")
            continue
        _store(db, code, values, source)
        db.commit()
        return source, "; ".join(errors) or None
    return None, "; ".join(errors)


def sync_indicator(db: Session, code: str) -> dict:
    today = today_chile()
    state = db.get(IndicatorSync, code)
    if state is None:
        state = IndicatorSync(code=code)
        db.add(state)

    source, error = _sync_year(db, code, today.year)
    if today.month == 12:
        # En diciembre ya se publican los primeros valores de enero; si aún no están, no es un error.
        _sync_year(db, code, today.year + 1)
    for year in range(HISTORY_FROM_YEAR, today.year):
        if not _year_is_complete(db, code, year):
            _sync_year(db, code, year)

    now = datetime.now(timezone.utc)
    state.last_attempt_at = now
    state.error = error
    if source:
        state.source = source
        state.last_success_at = now
        _update_global_param(db, code)
    db.commit()
    return {"code": code, "ok": source is not None, "source": source, "error": error}


def sync_all() -> list[dict]:
    """Sincroniza UF y UTM. Se ejecuta en un hilo: al arrancar, cada día y a pedido."""
    with _lock:
        db = SessionLocal()
        try:
            return [sync_indicator(db, code) for code in MODELS]
        finally:
            db.close()


def sync_or_502() -> dict:
    """Sincronización a pedido: informa el fallo en vez de darla por buena."""
    results = sync_all()
    failed = [f"{r['code']} ({r['error']})" for r in results if not r["ok"]]
    if failed:
        raise HTTPException(status_code=502, detail="No se pudo actualizar: " + ", ".join(failed))
    return {"message": "UF y UTM actualizadas desde " + ", ".join(sorted({r["source"] for r in results})),
            "results": results}

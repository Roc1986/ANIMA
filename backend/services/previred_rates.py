"""
Tasas previsionales por mes de remuneración, según los "Indicadores Previsionales" de Previred.

Es la única fuente de tasas para nóminas, liquidaciones, archivos Previred y simulador.
Los meses de 2026 vienen incluidos; los siguientes los agrega el super administrador.
"""
from datetime import date
from typing import Dict, Optional

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from models.imm_value import IMMValue
from models.legal_params import LegalParameter
from models.previred_rate import PreviredRate
from services.indicators import today_chile

AFPS = ("Capital", "Cuprum", "Habitat", "Planvital", "Provida", "Model", "Uno")


class Tasas(BaseModel):
    """Porcentajes tal como los publica Previred (1.79 = 1,79 %)."""
    sis: float = Field(ge=0, le=10)
    expectativa_vida: float = Field(ge=0, le=10)
    rentabilidad_protegida: float = Field(ge=0, le=10)
    capitalizacion_empleador: float = Field(ge=0, le=10)
    afp: Dict[str, float]                       # cargo del trabajador
    tope_afp_uf: float = Field(gt=0, le=1000)
    tope_afc_uf: float = Field(gt=0, le=1000)
    imm: float = Field(ge=100000, le=10000000)
    cesantia_trabajador: float = Field(default=0.6, ge=0, le=10)
    cesantia_empleador_indefinido: float = Field(default=2.4, ge=0, le=10)
    cesantia_empleador_plazo_fijo: float = Field(default=3.0, ge=0, le=10)
    cesantia_empleador_11_anos: float = Field(default=0.8, ge=0, le=10)

    @field_validator("afp")
    @classmethod
    def _todas_las_afp(cls, v):
        if set(v) != set(AFPS):
            raise ValueError("Debe indicar la tasa de las siete AFP")
        if not all(5 <= t <= 20 for t in v.values()):
            raise ValueError("Tasa de AFP fuera de rango")
        return v


class TasasPeriodo(Tasas):
    year: int
    month: int
    origen_year: int    # mes del que provienen; distinto del período si aún no se han cargado
    origen_month: int

    @property
    def cargadas(self) -> bool:
        return (self.year, self.month) == (self.origen_year, self.origen_month)

    @property
    def aviso(self) -> Optional[str]:
        if self.cargadas:
            return None
        return (f"TASAS PREVIRED: faltan las tasas de {self.month:02d}/{self.year}; se usaron las de "
                f"{self.origen_month:02d}/{self.origen_year}. Cárguelas antes de declarar.")

    def tasa_afp(self, nombre: str) -> float:
        clave = str(nombre).split(".")[-1].strip().lower().replace(" ", "")
        clave = {"modelo": "model"}.get(clave, clave)
        for afp, tasa in self.afp.items():
            if afp.lower() == clave:
                return tasa
        raise ValueError(f"AFP desconocida: {nombre}")


_AFP_2026 = {"Capital": 11.44, "Cuprum": 11.44, "Habitat": 11.27, "Planvital": 11.16,
             "Provida": 11.45, "Model": 10.58, "Uno": 10.46}


def _mes(sis, vida, rentabilidad, imm=553553, tope_afp=90.0, tope_afc=135.2) -> dict:
    return dict(sis=sis, expectativa_vida=vida, rentabilidad_protegida=rentabilidad,
                capitalizacion_empleador=0.1, afp=dict(_AFP_2026),
                tope_afp_uf=tope_afp, tope_afc_uf=tope_afc, imm=imm)


# Previred, "Indicadores Previsionales", remuneraciones de enero a diciembre de 2026.
OFICIALES = {
    (2026, 1): _mes(1.54, 0.90, 0.0, 539000, 89.9, 135.1),
    (2026, 2): _mes(1.54, 0.90, 0.0, 539000),
    (2026, 3): _mes(1.54, 0.90, 0.0, 539000),
    (2026, 4): _mes(1.62, 0.90, 0.0, 539000),
    # El PDF de mayo aún traía $539.000; el de junio informa que los $553.553 rigen desde mayo.
    (2026, 5): _mes(1.62, 0.90, 0.0),
    (2026, 6): _mes(1.62, 0.90, 0.0),
    (2026, 7): _mes(2.00, 0.90, 0.0),
    (2026, 8): _mes(1.78, 0.72, 0.90),
    (2026, 9): _mes(1.78, 0.72, 0.90),
    (2026, 10): _mes(1.78, 0.72, 0.90),
    (2026, 11): _mes(1.79, 0.71, 0.90),
    (2026, 12): _mes(1.79, 0.71, 0.90),
}


def tasas_periodo(db: Optional[Session], year: int, month: int) -> TasasPeriodo:
    """Tasas del mes. Si no están cargadas usa las del mes anterior más cercano y lo deja indicado."""
    meses = dict(OFICIALES)
    if db is not None:
        meses.update({(r.year, r.month): r.data for r in db.query(PreviredRate).all()})
    anteriores = [m for m in meses if m <= (year, month)]
    origen = max(anteriores) if anteriores else min(meses)
    datos = dict(meses[origen])
    if (year, month) < (2025, 8):  # la cotización de la Ley 21.735 partió en agosto de 2025
        datos.update(expectativa_vida=0, rentabilidad_protegida=0, capitalizacion_empleador=0)
    return TasasPeriodo(**datos, year=year, month=month, origen_year=origen[0], origen_month=origen[1])


def imm_for_period(db: Session, year: int, month: int) -> float:
    """Ingreso mínimo del mes: el de Previred o, si falta el mes, el último cargado por fecha."""
    tasas = tasas_periodo(db, year, month)
    if tasas.cargadas:
        return tasas.imm
    row = db.query(IMMValue).filter(IMMValue.date <= date(year, month, 1)).order_by(IMMValue.date.desc()).first()
    origen = date(tasas.origen_year, tasas.origen_month, 1)
    if row and (row.date > origen or origen > date(year, month, 1)):
        return float(row.value)
    return tasas.imm


# --- Parámetros legales que se muestran en pantalla y dependen de esta tabla ---

_PARAMS = {
    "IMM": lambda t: t.imm,
    "imm_value": lambda t: t.imm,
    "IMM_VALUE": lambda t: t.imm,
    "SIS_EMPLEADOR": lambda t: t.sis,
    "TOPE_IMPONIBLE_AFP_UF": lambda t: t.tope_afp_uf,
    "TOPE_IMPONIBLE_SALUD_UF": lambda t: t.tope_afp_uf,
    "TOPE_IMPONIBLE_AFC_UF": lambda t: t.tope_afc_uf,
    "CESANTIA_TRABAJADOR": lambda t: t.cesantia_trabajador,
    "CESANTIA_EMPLEADOR_INDEFINIDO": lambda t: t.cesantia_empleador_indefinido,
    "CESANTIA_EMPLEADOR_PLAZO_FIJO": lambda t: t.cesantia_empleador_plazo_fijo,
    **{f"AFP_{a.upper()}": (lambda t, a=a: t.afp[a]) for a in AFPS},
}


def es_parametro_previred(key: str) -> bool:
    return key in _PARAMS


def sync_legal_params(db: Session) -> None:
    """Deja los parámetros legales globales con los valores del mes en curso."""
    hoy = today_chile()
    tasas = tasas_periodo(db, hoy.year, hoy.month)
    fuente = f"Previred {tasas.origen_month:02d}/{tasas.origen_year}"
    for p in db.query(LegalParameter).filter(LegalParameter.company_id.is_(None),
                                             LegalParameter.key.in_(_PARAMS)).all():
        valor = _PARAMS[p.key](tasas)
        if float(p.value) != valor or p.source != fuente:
            p.value, p.source = valor, fuente
            p.effective_date = date(tasas.origen_year, tasas.origen_month, 1)
    db.commit()

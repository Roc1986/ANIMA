"""
Actualiza nóminas ya calculadas con las tasas oficiales de su mes, sin tocar las novedades
(días, horas extra, bonos, descuentos y adelantos se toman de la liquidación guardada).

Alcances:
- "empleador": solo los aportes del empleador. El líquido del trabajador no cambia.
- "completo": además gratificación, descuentos previsionales, impuesto y líquido.
"""
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from models.employee import Employee
from models.payroll import PayrollEntry, PayrollRun
from services.indicators import uf_row_for_period, utm_row_for_period
from services.payroll_calculator import ChileanPayrollCalculator
from services.previred_rates import imm_for_period, tasas_periodo

CAMPOS_EMPLEADOR = {
    "aporte_sis": "SIS",
    "aporte_expectativa_vida": "Expectativa de vida",
    "aporte_rentabilidad_protegida": "Rentabilidad protegida",
    "aporte_empleador_afp_reforma": "Capitalización individual (empleador)",
    "aporte_cesantia_empleador": "Cesantía empleador",
    "aporte_mutual_isl": "Mutual / ISL",
    "total_costo_empleador": "Costo empresa",
}
CAMPOS_TRABAJADOR = {
    "gratificacion": "Gratificación",
    "remuneracion_imponible": "Remuneración imponible",
    "descuento_afp": "AFP trabajador",
    "descuento_salud": "Salud",
    "descuento_cesantia": "Cesantía trabajador",
    "impuesto_unico": "Impuesto único",
    "liquido_pagar": "Líquido",
}
CAMPOS = {"empleador": CAMPOS_EMPLEADOR, "completo": {**CAMPOS_TRABAJADOR, **CAMPOS_EMPLEADOR}}


def legal_params(db: Session) -> dict:
    from models.legal_params import LegalParameter
    return {p.key: float(p.value) for p in db.query(LegalParameter).filter(
        LegalParameter.is_active == True, LegalParameter.company_id == None)}  # noqa: E711,E712


def _num(v) -> float:
    return float(v or 0)


def _calculator(db: Session, run: PayrollRun) -> ChileanPayrollCalculator:
    y, m = run.period_year, run.period_month
    return ChileanPayrollCalculator(
        uf_value=float(uf_row_for_period(db, y, m).value),
        utm_value=float(utm_row_for_period(db, y, m).value),
        imm_value=imm_for_period(db, y, m),
        legal_params=legal_params(db),
        period_year=y, period_month=m,
        tasas=tasas_periodo(db, y, m),
    )


def _recalcular(calc: ChileanPayrollCalculator, run: PayrollRun, e: PayrollEntry, emp: Employee) -> dict:
    """Liquidación completa con los haberes guardados y las tasas oficiales."""
    gratificacion = calc._calculate_gratificacion(_num(e.base_salary))
    if abs(gratificacion - _num(e.gratificacion)) <= 1:
        gratificacion = _num(e.gratificacion)

    # Un plan de Isapre sobre el 7 % se conserva; si está pactado en UF, se ajusta a la UF oficial.
    salud = _num(e.descuento_salud)
    base_salud = _num((e.breakdown or {}).get("base_salud") or e.remuneracion_imponible)
    plan = salud if salud > base_salud * calc.tasa_salud + 1 else 0
    if plan and emp.isapre_amount_type == "uf" and _num(run.uf_value) > 0:
        plan *= calc.uf_value / _num(run.uf_value)

    return calc.liquidar(
        sueldo_base_efectivo=_num(e.base_salary), gratificacion=gratificacion,
        oe_habiles=_num(e.overtime_weekday), oe_domingo=_num(e.overtime_sunday),
        bono_colacion=_num(e.bono_colacion), bono_movilizacion=_num(e.bono_movilizacion),
        bono_otros=_num(e.bono_otros), asignacion_familiar=_num(e.asignacion_familiar),
        afp_name=e.afp_name or emp.afp.value,
        health_system=(e.health_system or emp.health_system.value).upper(), isapre_amount=plan,
        contract_type=e.contract_type or "indefinido", hire_date=emp.hire_date,
        pension_alimenticia_tipo=e.pension_alimenticia_tipo or "pesos",
        pension_alimenticia_raw=_num(e.pension_alimenticia_raw),
        descuento_voluntario=_num(e.descuento_voluntario), descuento_vivienda=_num(e.descuento_vivienda),
        descuento_ccaf=_num(e.descuento_ccaf), descuento_otros=_num(e.descuento_otros),
        adelanto=_num(e.adelanto),
        dias_trabajados=e.dias_trabajados if e.dias_trabajados is not None else 30,
        dias_licencia=e.dias_licencia or 0, dias_vacaciones=e.dias_vacaciones or 0,
        horas_extra_habiles=_num(e.horas_extra_habiles), horas_extra_domingo=_num(e.horas_extra_domingo),
        previred_movement_code=e.previred_movement_code or "0", warnings=[],
    )


def _solo_empleador(calc: ChileanPayrollCalculator, e: PayrollEntry, emp: Employee) -> dict:
    contrato, imponible = e.contract_type or "indefinido", _num(e.remuneracion_imponible)
    aportes = calc.aportes_empleador(imponible, contrato, emp.hire_date)
    costo = _num(e.total_haberes) + sum(
        v for k, v in aportes.items() if k not in ("aporte_expectativa_vida", "aporte_rentabilidad_protegida"))
    return {**aportes, "total_costo_empleador": round(costo), "breakdown": {
        "tasas": calc.tasas_aplicadas(contrato, emp.hire_date),
        "base_afp": round(min(imponible, calc.tope_imponible_afp_clp)),
        "base_salud": round(min(imponible, calc.tope_imponible_salud_clp)),
        "base_afc": round(min(imponible, calc.tope_imponible_afc_clp)),
    }}


def _cambia(antes, despues) -> bool:
    # 1 peso puede venir solo del redondeo de los haberes guardados.
    return antes is None or abs(float(antes) - float(despues)) > 1


def _plan(db: Session, run: PayrollRun, alcance: str):
    calc = _calculator(db, run)
    filas = db.query(PayrollEntry, Employee).join(Employee, Employee.id == PayrollEntry.employee_id).filter(
        PayrollEntry.payroll_run_id == run.id).order_by(Employee.last_name, Employee.first_name).all()
    plan = []
    for e, emp in filas:
        nuevo = _recalcular(calc, run, e, emp) if alcance == "completo" else _solo_empleador(calc, e, emp)
        campos = [c for c in CAMPOS[alcance] if _cambia(getattr(e, c), nuevo[c])]
        plan.append((e, emp, nuevo, campos))
    return calc, plan


def _valores_run(calc) -> dict:
    return {"uf_value": calc.uf_value, "utm_value": calc.utm_value, "imm_value": calc.imm_value}


def comparar(db: Session, run: PayrollRun, alcance: str) -> dict:
    """Antes y después, sin guardar nada."""
    calc, plan = _plan(db, run, alcance)
    totales = []
    for campo, nombre in CAMPOS[alcance].items():
        antes = sum(_num(getattr(e, campo)) for e, _, _, _ in plan)
        despues = sum(n[campo] if campo in cs else _num(getattr(e, campo)) for e, _, n, cs in plan)
        # Antes las dos cotizaciones del Seguro Social se guardaban sumadas.
        sin_detalle = campo in ("aporte_expectativa_vida", "aporte_rentabilidad_protegida") and any(
            getattr(e, campo) is None for e, _, _, _ in plan)
        totales.append({"campo": campo, "nombre": nombre, "antes": None if sin_detalle else antes,
                        "despues": despues})
    if any(t["antes"] is None for t in totales):
        i = next(i for i, t in enumerate(totales) if t["campo"] == "aporte_expectativa_vida")
        totales.insert(i, {
            "campo": "aporte_seguro_social", "nombre": "Seguro Social (suma de los dos siguientes)",
            "antes": sum(_num(e.aporte_seguro_social) for e, _, _, _ in plan),
            "despues": sum(n["aporte_seguro_social"] for _, _, n, _ in plan)})
    return {
        "alcance": alcance,
        "hay_cambios": any(cs for _, _, _, cs in plan) or (alcance == "completo" and any(
            _cambia(getattr(run, k), v) for k, v in _valores_run(calc).items())),
        "referencia": [{"nombre": n, "antes": _num(getattr(run, k)), "despues": _valores_run(calc)[k]}
                       for k, n in (("uf_value", "UF"), ("utm_value", "UTM"), ("imm_value", "Ingreso mínimo"))],
        "totales": totales,
        "trabajadores": [{
            "employee_id": emp.id, "nombre": f"{emp.first_name} {emp.last_name}",
            "cambios": [{"nombre": CAMPOS[alcance][c], "despues": n[c],
                         "antes": None if getattr(e, c) is None else _num(getattr(e, c))} for c in cs],
        } for e, emp, n, cs in plan if cs],
    }


def aplicar(db: Session, run: PayrollRun, alcance: str, user_id: int) -> int:
    """Guarda los valores nuevos y deja los anteriores en el historial de cada liquidación."""
    calc, plan = _plan(db, run, alcance)
    completo = alcance == "completo"
    actualizadas = 0
    for e, _, nuevo, campos in plan:
        previo = dict(e.breakdown or {})
        if not campos:
            if completo:
                e.breakdown = {**previo, **_valores_run(calc)}
            continue
        detalle = nuevo.pop("breakdown")
        avisos = [w for w in (e.warnings or []) if not w.startswith(("TASAS PREVIRED", "SUELDO"))]
        nuevos = nuevo.pop("warnings", [])
        titulos = {w.split(":")[0] for w in nuevos}
        guardar = {k: v for k, v in nuevo.items() if k not in ("pension_alimenticia_tipo", "pension_alimenticia_raw")}
        historial = previo.pop("actualizaciones", []) + [{
            "fecha": datetime.now(timezone.utc).isoformat(), "usuario_id": user_id, "alcance": alcance,
            "antes": {k: float(v) for k in guardar
                      if isinstance(v := getattr(e, k), (int, float)) or hasattr(v, "as_tuple")},
        }]
        for k in ("ley21735_cap_pct", "ley21735_fapp_pct"):
            previo.pop(k, None)
        for k, v in guardar.items():
            setattr(e, k, v)
        e.warnings = [w for w in avisos if w.split(":")[0] not in titulos] + nuevos
        e.breakdown = {**previo, **detalle, "actualizaciones": historial}
        actualizadas += 1
    if completo:
        for k, v in _valores_run(calc).items():
            setattr(run, k, v)
    db.commit()
    return actualizadas

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Literal, Optional
from pydantic import BaseModel

from database import get_db
from models.payroll import PayrollRun, PayrollEntry, PayrollStatus
from models.employee import Employee
from models.contract import Contract
from schemas.payroll import (
    PayrollRunCreate, PayrollRunOut, PayrollEntryOut,
    PayrollRunDetail, PayrollCalculateRequest
)
from auth.jwt_handler import get_current_user, require_admin
from models.user import User
from models.accounting import JournalEntry
from models.company import Company
from models.document import Document, DocumentType
from services.payroll_calculator import ChileanPayrollCalculator
from services.payroll_update import aplicar, comparar, legal_params as legal_params_de
from services.previred_rates import imm_for_period, tasas_periodo
from services.pdf_generator import generate_liquidacion_pdf
from fastapi.responses import FileResponse
from dependencies import filter_by_company
from services.indicators import today_chile, uf_row_for_period, uf_row_today, utm_row_for_period, utm_row_today
import os

router = APIRouter()


def _get_uf_for_period(db: Session, year: int, month: int) -> float:
    return float(uf_row_for_period(db, year, month).value)


def _get_utm_for_period(db: Session, year: int, month: int) -> float:
    return float(utm_row_for_period(db, year, month).value)


@router.get("/iusc-table")
def get_iusc_table(
    utm_value: Optional[float] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns IUSC table in both UTM and CLP for the given UTM value."""
    from services.payroll_calculator import IUSC_TABLE_UTM
    if utm_value is None:
        utm_value = float(utm_row_today(db).value)
    rows = []
    for i, (desde, hasta, tasa, rebaja) in enumerate(IUSC_TABLE_UTM):
        rows.append({
            "tramo": i + 1,
            "desde_utm": desde,
            "hasta_utm": None if hasta == float('inf') else hasta,
            "desde_clp": round(desde * utm_value),
            "hasta_clp": None if hasta == float('inf') else round(hasta * utm_value),
            "tasa": tasa,
            "tasa_pct": f"{tasa*100:.1f}%",
            "cantidad_rebajar_utm": rebaja,
            "cantidad_rebajar_clp": round(rebaja * utm_value),
        })
    return {"utm_value": utm_value, "tabla": rows}


@router.get("/", response_model=List[PayrollRunOut])
def list_payroll_runs(
    company_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(PayrollRun).join(Company, PayrollRun.company_id == Company.id)
    q = filter_by_company(q, PayrollRun, current_user)
    if company_id and current_user.role == "super_admin":
        q = q.filter(PayrollRun.company_id == company_id)
    runs = q.order_by(PayrollRun.period_year.desc(), PayrollRun.period_month.desc()).all()
    # Attach company_name to each run
    company_map = {c.id: c.name for c in db.query(Company).all()}
    for run in runs:
        run.company_name = company_map.get(run.company_id, "—")
    return runs


@router.post("/", response_model=PayrollRunOut, status_code=201)
def create_payroll_run(
    data: PayrollRunCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    company_id = current_user.company_id
    if not company_id:
        raise HTTPException(status_code=400, detail="Se requiere company_id")

    existing = db.query(PayrollRun).filter(
        PayrollRun.company_id == company_id,
        PayrollRun.period_year == data.period_year,
        PayrollRun.period_month == data.period_month,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Ya existe una nómina para ese período")

    run_data = data.model_dump()
    run_data['company_id'] = company_id

    # UF, UTM and IMM always come from the published values of the period
    run_data['imm_value'] = imm_for_period(db, data.period_year, data.period_month)
    run_data['uf_value'] = _get_uf_for_period(db, data.period_year, data.period_month)
    run_data['utm_value'] = _get_utm_for_period(db, data.period_year, data.period_month)

    run = PayrollRun(**run_data)
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


@router.get("/{run_id}", response_model=PayrollRunDetail)
def get_payroll_run(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id == run_id).all()
    total_liquido = sum(e.liquido_pagar for e in entries)
    total_costo = sum(e.total_costo_empleador for e in entries)
    return PayrollRunDetail(
        run=run,
        entries=entries,
        total_liquido=total_liquido,
        total_costo_empresa=total_costo,
        total_trabajadores=len(entries),
        aviso_tasas=tasas_periodo(db, run.period_year, run.period_month).aviso,
        aportes_por_revisar=_aportes_por_revisar(db, run) if entries else False,
    )


def _aportes_por_revisar(db: Session, run: PayrollRun) -> bool:
    """True si los aportes guardados no son los de las tasas oficiales del mes."""
    if not tasas_periodo(db, run.period_year, run.period_month).cargadas:
        return False
    try:
        return comparar(db, run, "empleador")["hay_cambios"]
    except HTTPException:  # sin la UF del mes no se puede comparar
        return False


def _nomina_calculada(db: Session, run_id: int, user: User) -> PayrollRun:
    run = filter_by_company(db.query(PayrollRun).filter(PayrollRun.id == run_id), PayrollRun, user).first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    if run.status in (PayrollStatus.draft, PayrollStatus.cancelled):
        raise HTTPException(status_code=400, detail="La nómina debe estar calculada o aprobada")
    aviso = tasas_periodo(db, run.period_year, run.period_month).aviso
    if aviso:
        raise HTTPException(status_code=409, detail=aviso)
    return run


@router.get("/{run_id}/tasas-previred")
def comparar_con_previred(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Compara la nómina guardada con las tasas oficiales de su mes. No guarda nada."""
    run = _nomina_calculada(db, run_id, current_user)
    return {
        **{a: comparar(db, run, a) for a in ("empleador", "completo")},
        # Los asientos ya generados no se modifican solos.
        "tiene_asientos": db.query(JournalEntry).filter(JournalEntry.payroll_run_id == run_id).first() is not None,
    }


class ActualizarTasasRequest(BaseModel):
    alcance: Literal["empleador", "completo"]


@router.post("/{run_id}/tasas-previred")
def actualizar_con_previred(
    run_id: int,
    req: ActualizarTasasRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Aplica las tasas oficiales conservando las novedades y el estado de la nómina."""
    run = _nomina_calculada(db, run_id, current_user)
    n = aplicar(db, run, req.alcance, current_user.id)
    return {"message": f"{n} liquidaciones actualizadas", "actualizadas": n}


@router.post("/{run_id}/calculate")
def calculate_payroll(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    if run.status not in (PayrollStatus.draft,):
        raise HTTPException(status_code=400, detail="La nómina ya fue calculada o aprobada")

    # Refresh historical values from tables (ensures recalculate picks up correct period values)
    historical_imm = imm_for_period(db, run.period_year, run.period_month)
    historical_uf = _get_uf_for_period(db, run.period_year, run.period_month)
    historical_utm = _get_utm_for_period(db, run.period_year, run.period_month)
    run.imm_value = historical_imm
    run.uf_value = historical_uf
    run.utm_value = historical_utm
    db.flush()

    legal_params = legal_params_de(db)
    calculator = ChileanPayrollCalculator(
        uf_value=historical_uf,
        utm_value=historical_utm,
        imm_value=historical_imm,
        legal_params=legal_params,
        period_year=run.period_year,
        period_month=run.period_month,
        tasas=tasas_periodo(db, run.period_year, run.period_month),
    )

    employees = db.query(Employee).filter(
        Employee.company_id == run.company_id,
        Employee.is_active == True,
    ).all()
    created_entries = []

    for emp in employees:
        # Saltar empleados que aún no habían ingresado en este período
        if emp.hire_date:
            hire_year  = emp.hire_date.year
            hire_month = emp.hire_date.month
            if (hire_year, hire_month) > (run.period_year, run.period_month):
                continue  # empleado no existía en este período

        db.query(PayrollEntry).filter(
            PayrollEntry.payroll_run_id == run_id,
            PayrollEntry.employee_id == emp.id,
        ).delete()

        contract = db.query(Contract).filter(
            Contract.employee_id == emp.id,
            Contract.is_active == True,
        ).first()
        ct_raw = str(contract.contract_type) if contract else "indefinido"
        contract_type = ct_raw.split('.')[-1] if '.' in ct_raw else ct_raw

        result = calculator.calculate(
            employee=emp,
            contract_type=str(contract_type),
            dias_trabajados=30,
            dias_licencia=0,
            dias_vacaciones=0,
            horas_extra_habiles=0,
            horas_extra_domingo=0,
            bono_colacion=float(getattr(emp, 'bono_colacion', 0) or 0),
            bono_movilizacion=float(getattr(emp, 'bono_movilizacion', 0) or 0),
            bono_otros=0,
            asignacion_familiar=0,
            adelanto=0,
            descuento_otros=0,
            pension_alimenticia_tipo=str(getattr(emp, 'pension_alimenticia_tipo', None) or 'pesos'),
            pension_alimenticia_raw=float(getattr(emp, 'pension_alimenticia_raw', 0) or 0),
            descuento_voluntario=float(getattr(emp, 'descuento_voluntario', 0) or 0),
            descuento_vivienda=float(getattr(emp, 'descuento_vivienda', 0) or 0),
            descuento_ccaf=float(getattr(emp, 'descuento_ccaf', 0) or 0),
            is_first_month=False,
            permiso_sin_goce=False,
        )

        entry = PayrollEntry(
            payroll_run_id=run_id,
            employee_id=emp.id,
            **result,
        )
        db.add(entry)
        created_entries.append(entry)

    run.status = PayrollStatus.calculated
    db.commit()
    return {"message": f"Nómina calculada para {len(created_entries)} empleados"}


@router.post("/{run_id}/entry")
def add_or_update_entry(
    run_id: int,
    req: PayrollCalculateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")

    emp = db.query(Employee).filter(
        Employee.id == req.employee_id, Employee.company_id == run.company_id
    ).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    # Validar que el empleado ya trabajaba en este período
    if emp.hire_date:
        if (emp.hire_date.year, emp.hire_date.month) > (run.period_year, run.period_month):
            raise HTTPException(
                status_code=400,
                detail=f"El empleado ingresó el {emp.hire_date.strftime('%d/%m/%Y')}, "
                       f"no puede incluirse en la nómina de {run.period_month:02d}/{run.period_year}"
            )

    contract = db.query(Contract).filter(
        Contract.employee_id == emp.id,
        Contract.is_active == True,
    ).first()
    ct_raw = str(contract.contract_type) if contract else "indefinido"
    contract_type = ct_raw.split('.')[-1] if '.' in ct_raw else ct_raw

    legal_params = legal_params_de(db)
    calculator = ChileanPayrollCalculator(
        uf_value=float(run.uf_value),
        utm_value=float(run.utm_value),
        imm_value=float(run.imm_value),
        legal_params=legal_params,
        period_year=run.period_year,
        period_month=run.period_month,
        tasas=tasas_periodo(db, run.period_year, run.period_month),
    )

    try:
        result = calculator.calculate(
            employee=emp,
            contract_type=str(contract_type),
            dias_trabajados=req.dias_trabajados,
            dias_licencia=req.dias_licencia,
            dias_vacaciones=req.dias_vacaciones,
            horas_extra_habiles=float(req.horas_extra_habiles),
            horas_extra_domingo=float(req.horas_extra_domingo),
            bono_colacion=float(req.bono_colacion),
            bono_movilizacion=float(req.bono_movilizacion),
            bono_otros=float(req.bono_otros),
            asignacion_familiar=float(req.asignacion_familiar),
            adelanto=float(req.adelanto),
            descuento_otros=float(req.descuento_otros),
            pension_alimenticia_tipo=req.pension_alimenticia_tipo,
            pension_alimenticia_raw=float(req.pension_alimenticia_raw),
            descuento_voluntario=float(req.descuento_voluntario),
            descuento_vivienda=float(req.descuento_vivienda),
            descuento_ccaf=float(req.descuento_ccaf),
            is_first_month=req.is_first_month,
            permiso_sin_goce=req.permiso_sin_goce,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error al calcular nómina del empleado: {str(e)}")

    existing = db.query(PayrollEntry).filter(
        PayrollEntry.payroll_run_id == run_id,
        PayrollEntry.employee_id == req.employee_id,
    ).first()

    if existing:
        for k, v in result.items():
            setattr(existing, k, v)
    else:
        entry = PayrollEntry(payroll_run_id=run_id, employee_id=req.employee_id, **result)
        db.add(entry)

    db.commit()
    return {"message": "Entrada calculada correctamente", "data": result}


@router.post("/{run_id}/approve")
def approve_payroll(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    if run.status != PayrollStatus.calculated:
        raise HTTPException(status_code=400, detail="La nómina debe estar calculada primero")
    run.status = PayrollStatus.approved
    run.approved_by = current_user.id
    from datetime import datetime
    run.approved_at = datetime.utcnow()
    db.commit()
    return {"message": "Nómina aprobada"}


@router.post("/{run_id}/reopen")
def reopen_payroll(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    if run.status not in (PayrollStatus.approved, PayrollStatus.calculated):
        raise HTTPException(status_code=400, detail="Solo se pueden reabrir nóminas calculadas o aprobadas")
    run.status = PayrollStatus.draft
    run.approved_by = None
    run.approved_at = None
    db.commit()
    return {"message": "Nómina reabierta — puede agregar o modificar entradas y volver a aprobar"}


class UpdateRunParamsRequest(BaseModel):
    imm_value: float | None = None
    uf_value: float | None = None
    utm_value: float | None = None


@router.patch("/{run_id}/params")
def update_run_params(
    run_id: int,
    data: UpdateRunParamsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Update IMM/UF/UTM of a payroll run and reset to draft for recalculation."""
    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    if data.imm_value is not None:
        run.imm_value = data.imm_value
    if data.uf_value is not None:
        run.uf_value = data.uf_value
    if data.utm_value is not None:
        run.utm_value = data.utm_value
    run.status = PayrollStatus.draft
    db.commit()
    return {"message": f"Parámetros actualizados. Recalcula la nómina para aplicar los cambios.", "run_id": run_id}


class ReverseCalculateRequest(BaseModel):
    liquido_deseado: float
    afp: str = "Habitat"
    health_system: str = "FONASA"
    contract_type: str = "indefinido"
    isapre_monthly_amount: float = 0


class MockEmployee:
    def __init__(self, base_salary, afp, health_system, isapre_monthly_amount=0):
        self.base_salary = base_salary
        self.afp = afp
        self.health_system = health_system
        self.isapre_monthly_amount = isapre_monthly_amount
        self.second_last_name = None


@router.post("/reverse-calculate")
def reverse_calculate(
    req: ReverseCalculateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Calculates the required gross salary (sueldo base) to achieve a desired net pay (líquido).
    Uses iterative bisection to converge within $1.
    """
    legal_params = legal_params_de(db)

    # Use current reference values (approximate if no run context available)
    uf_value = float(uf_row_today(db).value)
    utm_value = float(utm_row_today(db).value)
    hoy = today_chile()
    tasas = tasas_periodo(db, hoy.year, hoy.month)

    calculator = ChileanPayrollCalculator(
        uf_value=uf_value,
        utm_value=utm_value,
        imm_value=imm_for_period(db, hoy.year, hoy.month),
        legal_params=legal_params,
        period_year=hoy.year,
        period_month=hoy.month,
        tasas=tasas,
    )
    try:
        tasas.tasa_afp(req.afp)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    liquido_deseado = req.liquido_deseado

    def calc_liquido(sueldo_base: float) -> dict:
        emp = MockEmployee(
            base_salary=sueldo_base,
            afp=req.afp,
            health_system=req.health_system,
            isapre_monthly_amount=req.isapre_monthly_amount,
        )
        return calculator.calculate(emp, contract_type=req.contract_type)

    # Bisection search
    lo = liquido_deseado * 0.9
    hi = liquido_deseado * 2.0

    # Expand hi if needed
    for _ in range(20):
        result = calc_liquido(hi)
        if result["liquido_pagar"] >= liquido_deseado:
            break
        hi *= 1.5

    best_result = None
    best_sueldo = hi

    for _ in range(50):
        mid = (lo + hi) / 2.0
        result = calc_liquido(mid)
        liquido = result["liquido_pagar"]

        if abs(liquido - liquido_deseado) <= 1:
            best_result = result
            best_sueldo = mid
            break

        if liquido < liquido_deseado:
            lo = mid
        else:
            hi = mid
            best_result = result
            best_sueldo = mid

    if best_result is None:
        best_result = calc_liquido(best_sueldo)

    sueldo_base_requerido = int(round(best_sueldo))
    # Recalculate with rounded value for clean output
    final_result = calc_liquido(sueldo_base_requerido)

    return {
        "liquido_deseado": int(liquido_deseado),
        "sueldo_base_requerido": sueldo_base_requerido,
        "remuneracion_imponible": final_result["remuneracion_imponible"],
        "gratificacion": final_result["gratificacion"],
        "descuento_afp": final_result["descuento_afp"],
        "descuento_salud": final_result["descuento_salud"],
        "descuento_cesantia": final_result["descuento_cesantia"],
        "impuesto_unico": final_result["impuesto_unico"],
        "total_descuentos": final_result["total_descuentos_previsionales"] + final_result["impuesto_unico"],
        "liquido_resultante": final_result["liquido_pagar"],
        "diferencia": final_result["liquido_pagar"] - int(liquido_deseado),
    }


@router.get("/{run_id}/entry/{entry_id}/pdf")
def get_liquidacion_pdf(
    run_id: int,
    entry_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    run = filter_by_company(q, PayrollRun, current_user).first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    entry = db.query(PayrollEntry).filter(
        PayrollEntry.id == entry_id,
        PayrollEntry.payroll_run_id == run_id,
    ).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Entrada no encontrada")
    emp = db.query(Employee).filter(Employee.id == entry.employee_id).first()
    company = db.query(Company).filter(Company.id == run.company_id).first() if run else None

    pdf_path = generate_liquidacion_pdf(entry=entry, employee=emp, payroll_run=run, company=company)

    # Auto-save to employee dossier
    exists = db.query(Document).filter(
        Document.employee_id == entry.employee_id,
        Document.document_type == DocumentType.liquidacion,
        Document.period_year == (run.period_year if run else None),
        Document.period_month == (run.period_month if run else None),
    ).first()
    if not exists:
        doc = Document(
            employee_id=entry.employee_id,
            document_type=DocumentType.liquidacion,
            title=f"Liquidación {run.period_month:02d}/{run.period_year}" if run else "Liquidación",
            file_path=pdf_path,
            period_year=run.period_year if run else None,
            period_month=run.period_month if run else None,
            generated_by=current_user.id,
        )
        db.add(doc)
        db.commit()

    return FileResponse(pdf_path, media_type="application/pdf", filename=os.path.basename(pdf_path))


@router.get("/{run_id}/liquidaciones/zip")
def download_all_liquidaciones_zip(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate a ZIP file with all liquidaciones PDF for a payroll run."""
    import zipfile, io
    from fastapi.responses import StreamingResponse

    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")

    entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id == run_id).all()
    if not entries:
        raise HTTPException(status_code=404, detail="No hay entradas en esta nómina")

    employee_ids = [e.employee_id for e in entries]
    employees = {emp.id: emp for emp in db.query(Employee).filter(Employee.id.in_(employee_ids)).all()}
    company = db.query(Company).filter(Company.id == run.company_id).first() if run.company_id else db.query(Company).first()

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        for entry in entries:
            emp = employees.get(entry.employee_id)
            if not emp:
                continue
            try:
                pdf_path = generate_liquidacion_pdf(entry=entry, employee=emp, payroll_run=run, company=company)
                rut_clean = (emp.rut or str(emp.id)).replace('.', '').replace('-', '')
                filename = f"liquidacion_{rut_clean}_{run.period_year}{run.period_month:02d}.pdf"
                zf.write(pdf_path, filename)
            except Exception:
                continue

    zip_buffer.seek(0)
    zip_name = f"liquidaciones_{run.period_year}{run.period_month:02d}.zip"
    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={zip_name}"},
    )


@router.post("/{run_id}/entry/{entry_id}/send-email")
def send_liquidacion_email_endpoint(
    run_id: int,
    entry_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Send liquidación PDF to employee's email."""
    from services.email_service import send_liquidacion_email

    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")

    entry = db.query(PayrollEntry).filter(
        PayrollEntry.id == entry_id,
        PayrollEntry.payroll_run_id == run_id,
    ).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Entrada no encontrada")

    emp = db.query(Employee).filter(Employee.id == entry.employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")
    if not emp.email:
        raise HTTPException(status_code=400, detail="El empleado no tiene email registrado")

    company = db.query(Company).filter(Company.id == run.company_id).first() if run.company_id else db.query(Company).first()

    try:
        from services.email_service import rut_password
        pdf_path = generate_liquidacion_pdf(entry=entry, employee=emp, payroll_run=run, company=company)
        employee_name = f"{emp.first_name} {emp.last_name}"
        pwd = rut_password(emp.rut) if emp.rut else None
        send_liquidacion_email(
            to_email=emp.email,
            employee_name=employee_name,
            period_month=run.period_month,
            period_year=run.period_year,
            pdf_path=pdf_path,
            pdf_password=pwd,
            smtp_host=company.smtp_host if company else None,
            smtp_port=company.smtp_port if company else None,
            smtp_user=company.smtp_user if company else None,
            smtp_password=company.smtp_password if company else None,
            smtp_from_name=company.smtp_from_name if company else None,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al enviar email: {str(e)}")

    return {"message": f"Liquidación enviada a {emp.email}"}


@router.post("/{run_id}/send-all-emails")
def send_all_liquidaciones_emails(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Send liquidación PDF to every employee with email in this payroll run."""
    from services.email_service import send_liquidacion_email, rut_password

    q = db.query(PayrollRun).filter(PayrollRun.id == run_id)
    q = filter_by_company(q, PayrollRun, current_user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")

    entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id == run_id).all()
    if not entries:
        raise HTTPException(status_code=404, detail="No hay entradas en esta nómina")

    employee_ids = [e.employee_id for e in entries]
    employees = {emp.id: emp for emp in db.query(Employee).filter(Employee.id.in_(employee_ids)).all()}
    company = db.query(Company).filter(Company.id == run.company_id).first() if run.company_id else db.query(Company).first()

    sent = []
    skipped = []
    errors = []

    for entry in entries:
        emp = employees.get(entry.employee_id)
        if not emp:
            skipped.append({"entry_id": entry.id, "reason": "empleado no encontrado"})
            continue
        if not emp.email:
            skipped.append({"employee": f"{emp.first_name} {emp.last_name}", "reason": "sin email"})
            continue
        try:
            pdf_path = generate_liquidacion_pdf(entry=entry, employee=emp, payroll_run=run, company=company)
            pwd = rut_password(emp.rut) if emp.rut else None
            send_liquidacion_email(
                to_email=emp.email,
                employee_name=f"{emp.first_name} {emp.last_name}",
                period_month=run.period_month,
                period_year=run.period_year,
                pdf_path=pdf_path,
                pdf_password=pwd,
                smtp_host=company.smtp_host if company else None,
                smtp_port=company.smtp_port if company else None,
                smtp_user=company.smtp_user if company else None,
                smtp_password=company.smtp_password if company else None,
                smtp_from_name=company.smtp_from_name if company else None,
            )
            sent.append({"employee": f"{emp.first_name} {emp.last_name}", "email": emp.email})
        except Exception as e:
            errors.append({"employee": f"{emp.first_name} {emp.last_name}", "error": str(e)})

    return {
        "sent": len(sent),
        "skipped": len(skipped),
        "errors": len(errors),
        "details": {"sent": sent, "skipped": skipped, "errors": errors},
    }

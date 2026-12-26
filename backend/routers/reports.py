from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session
from typing import Optional
import os

from database import get_db
from models.payroll import PayrollRun, PayrollEntry
from models.employee import Employee
from auth.jwt_handler import get_current_user, require_admin
from dependencies import filter_by_company
from models.user import User
from models.company import Company
from models.contract import Contract
from services.pdf_generator import generate_libro_remuneraciones_pdf
from services.excel_generator import generate_previred_excel, generate_previred_txt, generate_lre_excel
from services import dj1887
from services.previred_rates import tasas_periodo

router = APIRouter()


def _nomina_autorizada(run_id: int, db: Session, user: User) -> PayrollRun:
    """404 también si la nómina es de otra empresa, para no revelar que existe."""
    q = filter_by_company(db.query(PayrollRun).filter(PayrollRun.id == run_id), PayrollRun, user)
    run = q.first()
    if not run:
        raise HTTPException(status_code=404, detail="Nómina no encontrada")
    return run


@router.get("/libro-remuneraciones/{run_id}/pdf")
def libro_remuneraciones_pdf(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = _nomina_autorizada(run_id, db, current_user)

    entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id == run_id).all()
    employees = {e.id: e for e in db.query(Employee).all()}
    company = db.query(Company).filter(Company.id == run.company_id).first() if run.company_id else None

    pdf_path = generate_libro_remuneraciones_pdf(run=run, entries=entries, employees=employees, company=company)
    return FileResponse(pdf_path, media_type="application/pdf",
                        filename=f"libro_remuneraciones_{run.period_year}_{run.period_month:02d}.pdf")


@router.get("/previred/{run_id}/excel")
def previred_excel(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = _nomina_autorizada(run_id, db, current_user)

    entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id == run_id).all()
    employees = {e.id: e for e in db.query(Employee).all()}
    company = db.query(Company).filter(Company.id == run.company_id).first() if run.company_id else db.query(Company).first()

    excel_path = generate_previred_excel(run=run, entries=entries, employees=employees, company=company,
                                         tasas=tasas_periodo(db, run.period_year, run.period_month))
    return FileResponse(excel_path, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename=f"previred_{run.period_year}_{run.period_month:02d}.xlsx")


@router.get("/previred/{run_id}/txt")
def previred_txt(
    run_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = _nomina_autorizada(run_id, db, current_user)

    entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id == run_id).all()
    employees = {e.id: e for e in db.query(Employee).all()}

    txt_path = generate_previred_txt(run=run, entries=entries, employees=employees,
                                     tasas=tasas_periodo(db, run.period_year, run.period_month))
    return FileResponse(
        txt_path,
        media_type="text/plain",
        filename=f"previred_{run.period_year}_{run.period_month:02d}.txt",
    )


def _cargar_dj1887(year: int, company_id: Optional[int], db: Session, user: User):
    """Arma la DJ 1887 de una sola empresa. Solo super_admin puede elegir cuál."""
    if user.role != "super_admin":
        if company_id and company_id != user.company_id:
            raise HTTPException(status_code=403, detail="No tiene acceso a esta empresa")
        company_id = user.company_id
    if not company_id:
        raise HTTPException(status_code=400, detail="Seleccione la empresa que declara")
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        raise HTTPException(status_code=404, detail="Empresa no encontrada")

    runs = db.query(PayrollRun).filter(
        PayrollRun.period_year == year, PayrollRun.company_id == company_id).all()
    if not runs:
        raise HTTPException(status_code=404, detail="No hay nóminas para ese año")
    entries = db.query(PayrollEntry).filter(
        PayrollEntry.payroll_run_id.in_([r.id for r in runs])).all()
    employees = {e.id: e for e in db.query(Employee).filter(Employee.company_id == company_id).all()}
    contracts = db.query(Contract).filter(Contract.employee_id.in_(list(employees))).all()

    try:
        dj = dj1887.construir_dj1887(year, runs, entries, employees, contracts, company)
    except dj1887.DJ1887Error as e:
        raise HTTPException(status_code=422, detail=str(e))
    return dj, company


def _exigir_sin_errores(dj):
    if dj.errores:
        raise HTTPException(status_code=422, detail="Corrija antes de generar: " + " ".join(dj.errores))


def _descarga(contenido: bytes, media_type: str, filename: str) -> Response:
    return Response(contenido, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/dj1887/{year}/resumen")
def dj1887_resumen(
    year: int,
    company_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Errores, advertencias y totales que se digitan en el SII."""
    dj, company = _cargar_dj1887(year, company_id, db, current_user)
    return {
        "empresa": company.name,
        "anio_tributario": year + 1,
        "errores": dj.errores,
        "advertencias": dj.advertencias,
        "totales": [{"codigo": c, "concepto": g, "monto": m} for c, g, m in dj.totales()],
    }


@router.get("/dj1887/{year}/excel")
def dj1887_excel(
    year: int,
    company_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Planilla de revisión. Se entrega aunque haya errores, que quedan en la hoja Revisión."""
    dj, company = _cargar_dj1887(year, company_id, db, current_user)
    return _descarga(dj1887.generar_excel(dj, company),
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     f"DJ1887_AT{year + 1}_revision.xlsx")


@router.get("/dj1887/{year}/csv")
def dj1887_csv(
    year: int,
    company_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Archivo para el Importador de Datos del SII."""
    dj, _ = _cargar_dj1887(year, company_id, db, current_user)
    _exigir_sin_errores(dj)
    return _descarga(dj1887.generar_csv(dj), "text/csv", f"DJ1887_AT{year + 1}.csv")


@router.get("/dj1887/{year}/certificados")
def dj1887_certificados(
    year: int,
    company_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Certificados N° 6 en un ZIP, un PDF por trabajador."""
    dj, company = _cargar_dj1887(year, company_id, db, current_user)
    _exigir_sin_errores(dj)
    return _descarga(dj1887.generar_certificados_zip(dj, company), "application/zip",
                     f"certificados6_AT{year + 1}.zip")


@router.get("/lre/{year}/excel")
def lre_excel(
    year: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download LRE Excel for the given year (all approved/paid runs)."""
    company_id = current_user.company_id
    runs_q = filter_by_company(
        db.query(PayrollRun).filter(PayrollRun.period_year == year), PayrollRun, current_user)
    if company_id:
        runs_q = runs_q.filter(PayrollRun.company_id == company_id)
    runs = runs_q.all()
    if not runs:
        raise HTTPException(status_code=404, detail="No hay nóminas para ese año")

    company = db.query(Company).filter(Company.id == company_id).first() if company_id else None
    run_ids = [r.id for r in runs]
    all_entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id.in_(run_ids)).all()
    entries_by_run = {}
    for entry in all_entries:
        entries_by_run.setdefault(entry.payroll_run_id, []).append(entry)

    emp_ids = {e.employee_id for e in all_entries}
    employees = {e.id: e for e in db.query(Employee).filter(Employee.id.in_(emp_ids)).all()}

    filepath = generate_lre_excel(
        year=year,
        runs=runs,
        entries_by_run=entries_by_run,
        employees=employees,
        company=company,
    )
    return FileResponse(filepath, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename=f"LRE_{year}.xlsx")


@router.get("/dashboard/stats")
def dashboard_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from models.employee import Employee as Emp
    emp_q = db.query(Emp)
    run_q = db.query(PayrollRun)
    emp_q = filter_by_company(emp_q, Emp, current_user)
    run_q = filter_by_company(run_q, PayrollRun, current_user)
    total_employees = emp_q.filter(Emp.is_active == True).count()
    total_all = emp_q.count()

    latest_run = run_q.order_by(
        PayrollRun.period_year.desc(), PayrollRun.period_month.desc()
    ).first()

    latest_run_data = None
    if latest_run:
        entries = db.query(PayrollEntry).filter(PayrollEntry.payroll_run_id == latest_run.id).all()
        total_liquido = sum(float(e.liquido_pagar) for e in entries)
        total_costo = sum(float(e.total_costo_empleador) for e in entries)
        latest_run_data = {
            "id": latest_run.id,
            "period_year": latest_run.period_year,
            "period_month": latest_run.period_month,
            "status": latest_run.status,
            "total_liquido": total_liquido,
            "total_costo_empresa": total_costo,
            "num_empleados": len(entries),
        }

    return {
        "total_empleados_activos": total_employees,
        "total_empleados": total_all,
        "ultima_nomina": latest_run_data,
    }

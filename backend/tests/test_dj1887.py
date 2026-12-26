"""Ejecutar desde backend/: python -m pytest tests"""
import io
import os
import sys
import zipfile
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = "postgresql://no-se-usa/test"

# Los generadores existentes crean /app/uploads al importarse.
_makedirs = os.makedirs
os.makedirs = lambda p, *a, **k: None if str(p).startswith("/app") else _makedirs(p, *a, **k)

import openpyxl  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import models  # noqa: E402,F401
from auth.jwt_handler import get_current_user  # noqa: E402
from database import Base, get_db  # noqa: E402
from models.company import Company  # noqa: E402
from models.contract import Contract  # noqa: E402
from models.employee import Employee  # noqa: E402
from models.payroll import PayrollEntry, PayrollRun  # noqa: E402
from models.user import User  # noqa: E402
from routers import reports  # noqa: E402
from services import dj1887  # noqa: E402

RUTS = {1: "11.111.111-1", 2: "22.222.222-2", 3: "12.345.670-k"}


@pytest.fixture
def env():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add_all([Company(id=1, name="Uno & Cía", rut="76.000.000-0"[:-1] + _dv("76000000")),
                Company(id=2, name="Dos", rut="77000000-" + _dv("77000000"))])
    for i, empresa in ((1, 1), (2, 2), (3, 1)):
        db.add(Employee(id=i, company_id=empresa, rut=RUTS[i], first_name=f"N{i}", last_name="Peñá",
                        afp="habitat", health_system="fonasa", hire_date=date(2020, 1, 1),
                        position="x", base_salary=1))
    for empresa in (1, 2):
        for mes in range(1, 13):
            db.add(PayrollRun(id=empresa * 100 + mes, company_id=empresa, period_year=2026, period_month=mes,
                              status="approved", uf_value=1, utm_value=1, imm_value=1))
    db.commit()

    app = FastAPI()
    app.include_router(reports.router, prefix="/r")
    user = User(id=1, role="admin", company_id=1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    yield db, user, TestClient(app)
    db.close()


def _dv(cuerpo):
    return next(d for d in "0123456789K" if dj1887.rut_valido(cuerpo, d))


def pagar(db, emp, empresa=1, meses=range(1, 13), **kw):
    valores = dict(remuneracion_tributable=815000, total_descuentos_previsionales=185000,
                   remuneracion_imponible=1000000, impuesto_unico=0, contract_type="indefinido",
                   health_system="FONASA")
    valores.update(kw)
    for mes in meses:
        db.add(PayrollEntry(payroll_run_id=empresa * 100 + mes, employee_id=emp, **valores))
    db.commit()


def filas(client, **params):
    r = client.get("/r/dj1887/2026/csv", params=params)
    assert r.status_code == 200, r.text
    assert r.content.endswith(b"\r\n")
    return [x.split(";") for x in r.content.decode("ascii").splitlines()]


def resumen(client):
    r = client.get("/r/dj1887/2026/resumen").json()
    return r, {t["codigo"]: t["monto"] for t in r["totales"]}


def test_formato_y_actualizacion(env):
    db, _, c = env
    pagar(db, 3, impuesto_unico=1000, bono_colacion=50000, asignacion_familiar=10000)
    (f,) = filas(c)
    assert len(f) == 33 == len(dj1887.COLUMNAS)
    assert f[:2] == ["12345670", "K"]
    suma_factores = 12.295
    assert f[2] == str(round(815000 * suma_factores)) == "10020425"
    assert f[3] == str(round(1000 * suma_factores))
    assert f[5] == str(round(60000 * suma_factores))
    assert (f[4], f[6], f[7]) == ("0", "0", "0")
    assert f[8:20] == ["C"] * 12
    assert f[20] == "1"
    assert f[21:] == ["815000"] * 12


def test_no_mezcla_empresas(env):
    db, user, c = env
    pagar(db, 1)
    pagar(db, 2, empresa=2)
    assert [f[0] for f in filas(c)] == ["11111111"]
    for ruta in ("csv", "excel", "resumen", "certificados"):
        assert c.get(f"/r/dj1887/2026/{ruta}", params={"company_id": 2}).status_code == 403
    user.role, user.company_id = "super_admin", None
    assert c.get("/r/dj1887/2026/csv").status_code == 400
    assert [f[0] for f in filas(c, company_id=2)] == ["22222222"]


def test_excluye_borradores_y_avisa(env):
    db, _, c = env
    pagar(db, 1)
    db.get(PayrollRun, 103).status = "draft"
    db.delete(db.get(PayrollRun, 105))
    db.commit()
    (f,) = filas(c)
    assert f[8:13] == ["C", "C", "", "C", ""]
    assert f[23] == "0"
    avisos = " ".join(resumen(c)[0]["advertencias"])
    assert "borrador, no incluidas: Marzo." in avisos and "No hay nómina para: Mayo." in avisos


def test_siglas_parcial_y_finiquito(env):
    db, _, c = env
    pagar(db, 1, meses=range(1, 7))
    pagar(db, 3, contract_type="part_time")
    db.add(Contract(employee_id=1, contract_type="indefinido", start_date=date(2026, 3, 1),
                    weekly_hours=30, base_salary=1))
    db.get(Employee, 1).termination_date = date(2026, 6, 15)
    db.commit()
    f1, f3 = filas(c)
    assert f1[8:20] == ["C", "C", "P", "P", "P", "F"] + [""] * 6
    assert f3[8:20] == ["P"] * 12
    assert any("finiquitos no están incluidos" in a for a in resumen(c)[0]["advertencias"])


def test_recontratado_va_en_una_sola_linea(env):
    db, _, c = env
    db.add(Employee(id=4, company_id=1, rut="11111111-1", first_name="N1", last_name="P", afp="habitat",
                    health_system="fonasa", hire_date=date(2026, 7, 1), position="x", base_salary=1))
    pagar(db, 1, meses=range(1, 7))
    pagar(db, 4, meses=range(7, 13))
    (f,) = filas(c)
    assert f[2] == "10020425"


def test_totales_cuadran_con_detalle(env):
    db, _, c = env
    pagar(db, 1, aporte_sis=100)
    pagar(db, 3, meses=[1, 2], impuesto_unico=333, bono_movilizacion=777)
    fs = filas(c)
    _, t = resumen(c)
    for codigo, col in (("C13", 2), ("C14", 3), ("C16", 5)):
        assert t[codigo] == sum(int(f[col]) for f in fs)
    for i in range(12):
        assert t[f"C{49 + i}"] == sum(int(f[21 + i]) for f in fs)
    assert t["C6"] == 815000 * 14 and t["C7"] == 666 and t["C18"] == 2
    assert t["C36"] == 185000 * 14 + 100 * 12
    assert t["C12"] >= t["C13"]


def test_errores_bloquean_csv_y_certificados_pero_no_excel(env):
    db, _, c = env
    pagar(db, 1)
    db.get(Employee, 1).rut = "11.111.111-2"
    db.commit()
    for ruta in ("csv", "certificados"):
        r = c.get(f"/r/dj1887/2026/{ruta}")
        assert r.status_code == 422 and "RUT no es válido" in r.json()["detail"]
    r = c.get("/r/dj1887/2026/excel")
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Detalle", "Resumen", "Revisión"]
    assert "ERROR" in [x[0].value for x in wb["Revisión"].iter_rows()]


def test_avisa_isapre_y_tope(env):
    db, _, c = env
    pagar(db, 1, health_system="ISAPRE", descuento_salud=200000, remuneracion_imponible=5000000,
          breakdown={"base_salud": 1000000, "base_afp": 3500000})
    avisos = " ".join(resumen(c)[0]["advertencias"])
    assert "Isapre" in avisos and "Con tope sería $" in avisos


def test_anio_sin_factores(env):
    db, _, c = env
    db.add(PayrollRun(id=999, company_id=1, period_year=2025, period_month=1, status="approved",
                      uf_value=1, utm_value=1, imm_value=1))
    db.commit()
    assert c.get("/r/dj1887/2025/csv").status_code == 422


def test_certificado_coincide_con_dj(env):
    from pypdf import PdfReader
    db, _, c = env
    pagar(db, 1, impuesto_unico=1000, bono_colacion=50000)
    z = zipfile.ZipFile(io.BytesIO(c.get("/r/dj1887/2026/certificados").content))
    (nombre,) = z.namelist()
    pdf = PdfReader(io.BytesIO(z.read(nombre)))
    assert len(pdf.pages) == 1
    texto = pdf.pages[0].extract_text()
    for esperado in ("10.020.425", "12.295", "614.750", "11.111.111-1", "Uno & Cía", "1,050"):
        assert esperado in texto


@pytest.mark.parametrize("rut,ok", [("11.111.111-1", True), ("12345670-k", True), ("12345678-5", True),
                                    ("12345678-9", False), ("", False), (None, False)])
def test_rut(rut, ok):
    assert dj1887.rut_valido(*dj1887.separar_rut(rut)) is ok

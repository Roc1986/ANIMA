"""Autenticación y aislamiento entre empresas en toda la API."""
from datetime import date, datetime

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import test_dj1887  # noqa: F401  (prepara rutas de importación y entorno)
import config
from auth.jwt_handler import create_access_token, get_password_hash
from database import Base, get_db
from main import app
from models.attendance import Attendance
from models.company import Company
from models.contract import Contract
from models.document import Document
from models.employee import Employee
from models.payroll import PayrollEntry, PayrollRun
from models.user import User
from models.vacation import VacationRequest
from models.warning_letter import WarningLetter

CLAVE = "clave-de-prueba"
HASH = get_password_hash(CLAVE)
PUBLICAS = {"/", "/api/health", "/api/auth/login", "/api/auth/seed-admin", "/api/auth/seed-superadmin"}


@pytest.fixture
def db(tmp_path):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    app.dependency_overrides[get_db] = lambda: s
    yield s
    app.dependency_overrides.clear()
    s.close()


@pytest.fixture
def datos(db, tmp_path):
    """Empresa 1 y 2 con un registro de cada tipo; el id coincide con el de la empresa."""
    hoy = date(2026, 6, 1)
    for i in (1, 2):
        archivo = tmp_path / f"{i}.pdf"
        archivo.write_text("secreto")
        db.add_all([
            Company(id=i, name=f"Empresa {i}", rut="11111111-1"),
            User(id=i, email=f"a{i}@x.cl", hashed_password=HASH, full_name="A", role="company_admin", company_id=i),
            Employee(id=i, company_id=i, rut=f"{i}-9", first_name="N", last_name="A", afp="habitat",
                     health_system="fonasa", hire_date=date(2020, 1, 1), position="x", base_salary=500000),
            Contract(id=i, employee_id=i, contract_type="indefinido", start_date=hoy, base_salary=1,
                     end_date=date(2099, 1, 1), created_at=datetime.now()),
            Attendance(id=i, employee_id=i, date=hoy, attendance_type="regular", regular_hours=8,
                       overtime_weekday_hours=0, overtime_sunday_hours=0),
            WarningLetter(id=i, employee_id=i, date=hoy, type="verbal", reason="r", description="d"),
            VacationRequest(id=i, employee_id=i, start_date=hoy, end_date=hoy, days_requested=1, status="pending"),
            PayrollRun(id=i, company_id=i, period_year=2026, period_month=6, status="approved",
                       uf_value=40000, utm_value=70000, imm_value=553553),
            PayrollEntry(id=i, payroll_run_id=i, employee_id=i, base_salary=500000, remuneracion_imponible=600000),
            Document(id=i, employee_id=i, document_type="otro", title="t", file_path=str(archivo)),
            Document(id=10 + i, employee_id=None, document_type="otro", title="t", generated_by=i,
                     file_path=str(archivo)),
        ])
    db.add(User(id=8, email="v@x.cl", hashed_password=HASH, full_name="V", role="viewer"))
    db.add(User(id=9, email="s@x.cl", hashed_password=HASH, full_name="S", role="super_admin"))
    db.commit()
    return db


def como(user_id):
    return TestClient(app, headers={"Authorization": "Bearer " + create_access_token({"sub": str(user_id)})})


def test_toda_la_api_exige_sesion(db):
    c = TestClient(app)
    abiertas = set()
    rutas = [r for r in app.routes if isinstance(r, APIRoute)]
    assert len(rutas) > 80
    for r in rutas:
        url = r.path
        for nombre in r.param_convertors:
            url = url.replace("{%s}" % nombre, "1")
        for metodo in r.methods:
            if r.path not in PUBLICAS and c.request(metodo, url).status_code != 401:
                abiertas.add((metodo, r.path))
    assert not abiertas


FIN = {"employee_id": 2, "termination_date": "2026-06-30", "termination_cause": "159-1", "last_salary": 1,
       "calculation": {}}
AJENAS = [
    ("GET", "/api/employees/2", None),
    ("PUT", "/api/employees/2", {"first_name": "X"}),
    ("DELETE", "/api/employees/2", None),
    ("GET", "/api/contracts/2", None),
    ("GET", "/api/contracts/2/pdf", None),
    ("PUT", "/api/contracts/2", {"notes": "X"}),
    ("DELETE", "/api/contracts/2", None),
    ("POST", "/api/contracts/", {"employee_id": 2, "contract_type": "indefinido", "start_date": "2026-01-01",
                                 "base_salary": 1}),
    ("GET", "/api/attendance/summary/2?year=2026&month=6", None),
    ("POST", "/api/attendance/", {"employee_id": 2, "date": "2026-06-02"}),
    ("POST", "/api/attendance/bulk", {"records": [{"employee_id": 1, "date": "2026-06-02"},
                                                  {"employee_id": 2, "date": "2026-06-02"}]}),
    ("POST", "/api/attendance/bulk-period", {"employee_id": 2, "start_date": "2026-06-02",
                                             "end_date": "2026-06-03"}),
    ("PUT", "/api/attendance/2", {"notes": "X"}),
    ("DELETE", "/api/attendance/2", None),
    ("GET", "/api/vacations/2", None),
    ("GET", "/api/vacations/2/balance", None),
    ("GET", "/api/vacations/2/pdf", None),
    ("POST", "/api/vacations/requests", {"employee_id": 2, "start_date": "2026-06-01", "end_date": "2026-06-01"}),
    ("PUT", "/api/vacations/requests/2/approve", {}),
    ("PUT", "/api/vacations/requests/2/reject", {"notes": "X"}),
    ("GET", "/api/warning-letters/2", None),
    ("GET", "/api/warning-letters/2/pdf", None),
    ("POST", "/api/warning-letters/", {"employee_id": 2, "date": "2026-06-01", "type": "verbal", "reason": "r",
                                       "description": "d"}),
    ("DELETE", "/api/warning-letters/2", None),
    ("GET", "/api/documents/2/download", None),
    ("GET", "/api/documents/12/download", None),
    ("DELETE", "/api/documents/2", None),
    ("GET", "/api/finiquito/last-imponible/2", None),
    ("GET", "/api/finiquito/afc-estimate/2", None),
    ("POST", "/api/finiquito/calculate", FIN),
    ("POST", "/api/finiquito/generate-pdf", FIN),
    ("POST", "/api/finiquito/confirm", FIN),
    ("GET", "/api/payroll/2", None),
    ("GET", "/api/payroll/2/entry/2/pdf", None),
    ("GET", "/api/payroll/2/liquidaciones/zip", None),
    ("POST", "/api/payroll/2/calculate", None),
    ("POST", "/api/payroll/1/entry", {"employee_id": 2}),
    ("GET", "/api/reports/libro-remuneraciones/2/pdf", None),
    ("GET", "/api/reports/previred/2/excel", None),
    ("GET", "/api/reports/previred/2/txt", None),
]


@pytest.mark.parametrize("metodo,url,cuerpo", AJENAS, ids=lambda v: v if isinstance(v, str) else "")
def test_no_accede_a_otra_empresa(datos, metodo, url, cuerpo):
    r = como(1).request(metodo, url, json=cuerpo)
    assert r.status_code == 404, r.text
    assert datos.get(Employee, 2).is_active and datos.get(Contract, 2).is_active
    assert datos.query(Attendance).count() == 2


@pytest.mark.parametrize("url", [a[1] for a in AJENAS if a[0] == "GET" and "/pdf" not in a[1]
                                 and "/reports/" not in a[1] and "zip" not in a[1]])
def test_si_accede_a_la_propia(datos, url):
    assert como(2).get(url).status_code == 200
    assert como(9).get(url).status_code == 200


@pytest.mark.parametrize("url", ["employees", "contracts", "attendance", "documents", "warning-letters",
                                 "vacations", "vacations/requests", "contracts/expiring-soon?days=99999"])
def test_listados(datos, url):
    sep = "&" if "?" in url else "?"
    base = f"/api/{url}" if "/" in url else f"/api/{url}/"
    clave = "id" if url == "employees" else "employee_id"

    def ids(usuario, extra=""):
        r = como(usuario).get(base + extra)
        assert r.status_code == 200, r.text
        return {x[clave] for x in r.json()} - {None}

    assert ids(1) == {1}
    assert ids(9) == {1, 2}
    assert ids(8) == set()  # usuario sin empresa
    if url not in ("employees", "vacations") and "expiring" not in url:
        assert ids(1, f"{sep}employee_id=2") == set()


def test_usuario_sin_empresa_no_ve_totales(datos):
    r = como(8).get("/api/reports/dashboard/stats").json()
    assert r["total_empleados"] == 0 and r["ultima_nomina"] is None
    assert como(8).get("/api/reports/lre/2026/excel").status_code == 404


def test_empleado_se_crea_en_la_empresa_propia(datos):
    cuerpo = {"company_id": 2, "rut": "5-1", "first_name": "a", "last_name": "b", "afp": "Habitat",
              "health_system": "FONASA", "hire_date": "2026-01-01", "position": "x", "base_salary": 1}
    r = como(1).post("/api/employees/", json=cuerpo)
    assert r.status_code == 201, r.text
    assert datos.get(Employee, r.json()["id"]).company_id == 1


def test_registro_de_usuarios(datos):
    def crear(usuario, rol, **extra):
        cuerpo = {"email": f"{rol}{usuario}@example.com", "password": "x" * 12, "full_name": "x", "role": rol}
        return como(usuario).post("/api/auth/register", json={**cuerpo, **extra})

    assert crear(8, "viewer").status_code == 403
    assert crear(1, "super_admin").status_code == 403
    assert crear(1, "viewer", company_id=2).json()["company_id"] == 1
    assert crear(9, "viewer").status_code == 400
    assert crear(9, "accountant", company_id=2).json()["company_id"] == 2


def test_datos_de_prueba_solo_super_admin(datos):
    assert como(1).post("/api/seed/employees").status_code == 403


def test_cambio_de_clave(datos):
    c = como(1)
    url = "/api/auth/change-password"
    assert c.post(url, json={"current_password": "mala", "new_password": "nueva-clave-1"}).status_code == 400
    assert c.post(url, json={"current_password": CLAVE, "new_password": "corta"}).status_code == 422
    assert c.post(url, json={"current_password": CLAVE, "new_password": "nueva-clave-1"}).status_code == 200
    login = {"email": "a1@example.com"}
    datos.get(User, 1).email = login["email"]
    datos.commit()
    assert c.post("/api/auth/login", json={**login, "password": CLAVE}).status_code == 401
    assert c.post("/api/auth/login", json={**login, "password": "nueva-clave-1"}).status_code == 200


def test_admin_inicial_una_sola_vez_y_con_clave_aleatoria(db):
    c = TestClient(app)
    r = c.post("/api/auth/seed-admin")
    assert r.status_code == 200
    cred = {k: r.json()[k] for k in ("email", "password")}
    assert cred["password"] != "Admin1234!"
    assert c.post("/api/auth/login", json=cred).status_code == 200
    assert c.post("/api/auth/seed-admin").status_code == 400
    assert c.post("/api/auth/seed-superadmin").status_code == 400


def test_secret_key_publica_no_se_usa():
    assert config.settings.SECRET_KEY not in config.PUBLIC_SECRET_KEYS


GLOBALES = [
    ("POST", "/api/ai-legal/parameters/seed", None),
    ("PUT", "/api/ai-legal/parameters/UF", {"key": "UF", "value": 1}),
    ("POST", "/api/ai-legal/approve-proposal", {"audit_id": 1, "approved": True}),
] + [(m, f"/api/{v}-values/{r}", c) for v in ("uf", "imm", "utm") for m, r, c in (
    ("POST", "", {"date": "2026-01-01", "value": 1}), ("DELETE", "1", None), ("POST", "seed", None))
] + [("POST", f"/api/{v}-values/sync-historical", None) for v in ("uf", "utm")]


@pytest.mark.parametrize("metodo,url,cuerpo", GLOBALES, ids=lambda v: v if isinstance(v, str) else "")
def test_valores_globales_solo_super_admin(datos, metodo, url, cuerpo):
    assert como(1).request(metodo, url, json=cuerpo).status_code == 403


def test_super_admin_modifica_y_empresa_lee(datos):
    s, c = como(9), como(1)
    assert s.post("/api/ai-legal/parameters/seed").status_code == 200
    assert s.put("/api/ai-legal/parameters/UF", json={"key": "UF", "value": 41000}).status_code == 200
    valores = {p["key"]: float(p["value"]) for p in c.get("/api/ai-legal/parameters").json()}
    assert valores["UF"] == 41000
    for v in ("uf", "imm", "utm"):
        r = s.post(f"/api/{v}-values/", json={"date": "2026-01-01", "value": 5})
        assert r.status_code == 201, r.text
        assert c.get(f"/api/{v}-values/for-date?query_date=2026-01-15").status_code == 200

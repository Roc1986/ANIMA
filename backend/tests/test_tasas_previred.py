"""Tasas oficiales de Previred 2026 y actualización de nóminas ya calculadas."""
from datetime import date
from types import SimpleNamespace

import pytest

from models.employee import Employee
from models.imm_value import IMMValue
from models.legal_params import LegalParameter
from models.payroll import PayrollEntry, PayrollRun
from models.uf_value import UFValue
from models.utm_value import UTMValue
from services import excel_generator, previred_rates
from services.payroll_calculator import ChileanPayrollCalculator
from services.previred_rates import imm_for_period, tasas_periodo
from tests.test_seguridad import como, datos, db  # noqa: F401

# mes: (SIS, expectativa de vida, rentabilidad protegida, ingreso mínimo, tope AFP, tope AFC)
PDF = {
    1: (1.54, .90, 0, 539000, 89.9, 135.1), 2: (1.54, .90, 0, 539000, 90, 135.2),
    3: (1.54, .90, 0, 539000, 90, 135.2), 4: (1.62, .90, 0, 539000, 90, 135.2),
    5: (1.62, .90, 0, 553553, 90, 135.2), 6: (1.62, .90, 0, 553553, 90, 135.2),
    7: (2.00, .90, 0, 553553, 90, 135.2), 8: (1.78, .72, .90, 553553, 90, 135.2),
    9: (1.78, .72, .90, 553553, 90, 135.2), 10: (1.78, .72, .90, 553553, 90, 135.2),
    11: (1.79, .71, .90, 553553, 90, 135.2), 12: (1.79, .71, .90, 553553, 90, 135.2),
}


def calcular(year, month, bruto=1_000_000, afp="Habitat", contrato="indefinido", ingreso=date(2024, 1, 1), uf=40000):
    c = ChileanPayrollCalculator(uf, 70000, 553553, period_year=year, period_month=month)
    c.gratif_porcentaje = 0  # imponible = sueldo, para comparar con los porcentajes del PDF
    emp = SimpleNamespace(base_salary=bruto, afp=afp, health_system="FONASA", isapre_monthly_amount=0,
                          hire_date=ingreso)
    return c.calculate(emp, contract_type=contrato)


@pytest.mark.parametrize("mes", PDF)
def test_aportes_de_cada_mes_segun_pdf(mes):
    sis, vida, rent, _, tope_afp, tope_afc = PDF[mes]
    r = calcular(2026, mes)
    assert r["aporte_sis"] == round(sis * 10000)
    assert r["aporte_expectativa_vida"] == round(vida * 10000)
    assert r["aporte_rentabilidad_protegida"] == round(rent * 10000)
    assert r["aporte_seguro_social"] == round((vida + rent) * 10000)
    assert r["aporte_empleador_afp_reforma"] == 1000
    assert r["total_costo_empleador"] == 1_000_000 + 24000 + 9300 + 1000 + round((sis + vida + rent) * 10000)
    assert r["warnings"] == []
    alto = calcular(2026, mes, bruto=9_000_000)
    assert alto["aporte_sis"] == round(tope_afp * 40000 * sis / 100)
    assert alto["aporte_cesantia_empleador"] == round(tope_afc * 40000 * .024)


@pytest.mark.parametrize("afp,tasa", [("Capital", 11.44), ("Cuprum", 11.44), ("Habitat", 11.27), ("Planvital", 11.16),
                                      ("Provida", 11.45), ("Model", 10.58), ("Modelo", 10.58), ("Uno", 10.46)])
def test_afp_del_trabajador(afp, tasa):
    assert calcular(2026, 12, afp=afp)["descuento_afp"] == round(tasa * 10000)


def test_afp_desconocida_no_usa_otra_tasa():
    with pytest.raises(ValueError):
        calcular(2026, 12, afp="Otra")


@pytest.mark.parametrize("contrato,ingreso,trabajador,empleador", [
    ("indefinido", date(2015, 12, 2), 6000, 24000),
    ("indefinido", date(2015, 12, 1), 0, 8000),
    ("plazo_fijo", date(2010, 1, 1), 0, 30000),
])
def test_cesantia(contrato, ingreso, trabajador, empleador):
    r = calcular(2026, 12, contrato=contrato, ingreso=ingreso)
    assert (r["descuento_cesantia"], r["aporte_cesantia_empleador"]) == (trabajador, empleador)


def test_mes_sin_tasas_avisa_y_se_puede_cargar(datos):  # noqa: F811
    t = tasas_periodo(datos, 2027, 1)
    assert t.sis == 1.79 and "01/2027" in t.aviso and "12/2026" in t.aviso
    assert any(w.startswith("TASAS PREVIRED") for w in calcular(2027, 1)["warnings"])

    cuerpo = {**tasas_periodo(datos, 2026, 12).model_dump(), "sis": 1.9, "imm": 560000}
    assert como(1).put("/api/previred-rates/2027/1", json=cuerpo).status_code == 403
    assert como(9).put("/api/previred-rates/2027/1", json={**cuerpo, "afp": {"Uno": 10}}).status_code == 422
    assert como(9).put("/api/previred-rates/2027/1", json=cuerpo).status_code == 200
    t = tasas_periodo(datos, 2027, 1)
    assert (t.sis, t.aviso, imm_for_period(datos, 2027, 1)) == (1.9, None, 560000)
    r = como(1).get("/api/previred-rates/").json()["meses"]
    assert (r[0]["year"], r[0]["editada"], r[1]["editada"], len(r)) == (2027, True, False, 13)
    assert como(9).delete("/api/previred-rates/2027/1").status_code == 200
    assert tasas_periodo(datos, 2027, 1).aviso


def test_ingreso_minimo(db):  # noqa: F811
    db.add_all([IMMValue(date=date(2025, 3, 1), value=510650), IMMValue(date=date(2026, 5, 1), value=553553)])
    db.commit()
    assert [imm_for_period(db, 2026, m) for m in PDF] == [v[3] for v in PDF.values()]
    assert imm_for_period(db, 2025, 6) == 510650
    assert imm_for_period(db, 2027, 1) == 553553
    db.add(IMMValue(date=date(2027, 1, 1), value=570000))
    db.commit()
    assert imm_for_period(db, 2027, 1) == 570000


def test_parametros_en_pantalla_siguen_a_previred(datos, monkeypatch):  # noqa: F811
    monkeypatch.setattr(previred_rates, "today_chile", lambda: date(2026, 7, 15))
    s = como(9)
    assert s.post("/api/ai-legal/parameters/seed").status_code == 200
    p = {x.key: float(x.value) for x in datos.query(LegalParameter)}
    assert (p["IMM"], p["SIS_EMPLEADOR"], p["AFP_PROVIDA"], p["AFP_UNO"]) == (553553, 2.0, 11.45, 10.46)
    for r in (s.put("/api/ai-legal/parameters/AFP_UNO", json={"key": "AFP_UNO", "value": 1}),
              s.put("/api/super/global-params/SIS_EMPLEADOR", json={"value": 1})):
        assert r.status_code == 400 and "Previred" in r.json()["detail"]


# --- Nóminas ya calculadas ---

@pytest.fixture
def antigua(datos):  # noqa: F811
    """Diciembre 2026 aprobada con las tasas antiguas y con novedades."""
    datos.add_all([UFValue(date=date(2026, 12, 31), value=40000, source="SII"),
                   UTMValue(date=date(2026, 12, 1), value=70000, source="SII"),
                   PayrollRun(id=50, company_id=1, period_year=2026, period_month=12, status="approved",
                              uf_value=40000, utm_value=70000, imm_value=553553)])
    datos.get(Employee, 1).afp = "provida"
    # sueldo 700.000 + gratificación 175.000 + horas extra 75.000 + bono 50.000 = 1.000.000
    datos.add(PayrollEntry(
        id=50, payroll_run_id=50, employee_id=1, base_salary=700000, gratificacion=175000, overtime_weekday=75000,
        horas_extra_habiles=9, bono_otros=50000, bono_colacion=40000, total_haberes=1040000,
        remuneracion_imponible=1000000, remuneracion_tributable=809600, descuento_afp=114400, descuento_salud=70000,
        descuento_cesantia=6000, total_descuentos_previsionales=190400, adelanto=30000, liquido_pagar=819600,
        aporte_cesantia_empleador=24000, aporte_sis=16200, aporte_seguro_social=9000,
        aporte_empleador_afp_reforma=1000, aporte_mutual_isl=9300, total_costo_empleador=1099500,
        dias_trabajados=30, afp_name="Provida", afp_rate=0.1144, health_system="FONASA", contract_type="indefinido",
        breakdown={"uf_value": 40000, "base_salud": 1000000}, warnings=[]))
    datos.commit()
    return datos


def test_comparar_no_guarda(antigua):
    c = como(1)
    assert c.get("/api/payroll/50").json()["aportes_por_revisar"] is True
    r = c.get("/api/payroll/50/tasas-previred")
    assert r.status_code == 200, r.text
    t = {x["campo"]: (x["antes"], x["despues"]) for x in r.json()["completo"]["totales"]}
    assert t["aporte_sis"] == (16200, 17900) and t["descuento_afp"] == (114400, 114500)
    assert t["aporte_expectativa_vida"] == (None, 7100) and t["aporte_seguro_social"] == (9000, 16100)
    assert t["liquido_pagar"] == (819600, 819500) and t["gratificacion"] == (175000, 175000)
    assert antigua.get(PayrollEntry, 50).aporte_sis == 16200


@pytest.mark.parametrize("alcance,liquido,afp", [("empleador", 819600, 114400), ("completo", 819500, 114500)])
def test_actualizar_conserva_novedades(antigua, alcance, liquido, afp):
    c = como(1)
    assert c.post("/api/payroll/50/tasas-previred", json={"alcance": alcance}).json()["actualizadas"] == 1
    e = antigua.get(PayrollEntry, 50)
    antigua.refresh(e)
    assert (e.liquido_pagar, e.descuento_afp) == (liquido, afp)
    assert (e.aporte_sis, e.aporte_expectativa_vida, e.aporte_rentabilidad_protegida) == (17900, 7100, 9000)
    assert e.total_costo_empleador == 1040000 + 24000 + 17900 + 16100 + 1000 + 9300
    assert (e.overtime_weekday, e.bono_otros, e.adelanto, e.horas_extra_habiles) == (75000, 50000, 30000, 9)
    assert antigua.get(PayrollRun, 50).status == "approved"
    assert e.breakdown["actualizaciones"][0]["antes"]["aporte_sis"] == 16200
    detalle = c.get("/api/payroll/50").json()
    assert detalle["aportes_por_revisar"] is False
    # Repetir no cambia nada ni agrega historial.
    assert c.post("/api/payroll/50/tasas-previred", json={"alcance": alcance}).json()["actualizadas"] == 0


def test_isapre_en_uf_y_uf_oficial(antigua):
    emp, e, run = (antigua.get(m, i) for m, i in ((Employee, 1), (PayrollEntry, 50), (PayrollRun, 50)))
    emp.isapre_amount_type, e.health_system, e.descuento_salud, run.uf_value = "uf", "ISAPRE", 117000, 39000
    antigua.commit()
    como(1).post("/api/payroll/50/tasas-previred", json={"alcance": "completo"})
    antigua.refresh(e), antigua.refresh(run)
    assert (e.descuento_salud, run.uf_value) == (120000, 40000)


def test_actualizar_exige_permiso_y_tasas(antigua):
    for metodo, cuerpo in (("GET", None), ("POST", {"alcance": "completo"})):
        assert como(2).request(metodo, "/api/payroll/50/tasas-previred", json=cuerpo).status_code == 404
        assert como(8).request(metodo, "/api/payroll/50/tasas-previred", json=cuerpo).status_code == 403
    antigua.get(PayrollRun, 50).period_year = 2027
    antigua.commit()
    r = como(1).get("/api/payroll/50/tasas-previred")
    assert r.status_code == 409 and "faltan" in r.json()["detail"]


@pytest.mark.parametrize("actualizada", [False, True])
def test_archivos_previred(antigua, monkeypatch, tmp_path, actualizada):
    monkeypatch.setattr(excel_generator, "UPLOAD_DIR", str(tmp_path))
    c = como(1)
    if actualizada:
        c.post("/api/payroll/50/tasas-previred", json={"alcance": "completo"})
    campos = c.get("/api/reports/previred/50/txt").text.split(";")
    assert len(campos) == 105
    assert (campos[27], campos[28], campos[93], campos[94]) == (
        "115500" if actualizada else "115400", "17900", "7100", "9000")
    import openpyxl
    (tmp_path / "x.xlsx").write_bytes(c.get("/api/reports/previred/50/excel").content)
    ws = openpyxl.load_workbook(tmp_path / "x.xlsx").active
    assert [ws.cell(3, i).value for i in (15, 20, 21)] == [17900, 7100, 9000]
    assert "1.79%" in ws.cell(2, 15).value


def test_pago_de_cotizaciones_incluye_seguro_social(antigua):
    c = como(1)
    c.post("/api/payroll/50/tasas-previred", json={"alcance": "completo"})
    r = c.post("/api/accounting/journal/pago-cotizaciones/50")
    assert r.status_code == 200, r.text
    lineas = r.json()["lines"]
    total = 114500 + 1000 + 70000 + 6000 + 24000 + 17900 + 16100
    assert sum(float(x["debe"]) for x in lineas) == sum(float(x["haber"]) for x in lineas) == total
    assert c.get("/api/payroll/50/tasas-previred").json()["tiene_asientos"] is True



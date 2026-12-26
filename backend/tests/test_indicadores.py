"""UF y UTM desde el SII: lectura, validación, respaldo y uso en las nóminas."""
from datetime import date
from pathlib import Path

import httpx
import pytest

from test_seguridad import como, datos, db  # noqa: F401  (fixtures)
from models.legal_params import LegalParameter
from models.payroll import PayrollRun
from models.uf_value import UFValue
from models.utm_value import UTMValue
from services import indicators, indicators_sync as sync

DATOS = Path(__file__).parent / "datos"


def pagina(code, year):
    return (DATOS / f"sii_{code}{year}.htm").read_text()


@pytest.fixture
def red(monkeypatch):
    """Simula el SII (páginas reales de 2026 y 2027) el 26/12/2026; mindicador.cl caído."""
    monkeypatch.setattr(sync, "today_chile", lambda: date(2026, 12, 26))
    monkeypatch.setattr(indicators, "today_chile", lambda: date(2026, 12, 26))
    monkeypatch.setattr(sync, "HISTORY_FROM_YEAR", 2026)
    paginas = {f"https://www.sii.cl/valores_y_fechas/{c}/{c}{y}.htm": pagina(c, y)
               for c in ("uf", "utm") for y in (2026, 2027)}

    def get(url, **_):
        r = paginas.get(url)
        pedido = httpx.Request("GET", url)
        if r is None:
            return httpx.Response(503, request=pedido)
        return httpx.Response(200, request=pedido, **({"text": r} if isinstance(r, str) else {"json": r}))

    monkeypatch.setattr(sync.httpx, "get", get)
    return paginas


def sincronizar(db):
    return [sync.sync_indicator(db, c) for c in ("UF", "UTM")]


def uf(db, *dia):
    row = db.query(UFValue).filter(UFValue.date == date(*dia)).first()
    return row and float(row.value)


def test_guarda_los_valores_del_sii(db, red):
    assert all(r["ok"] and r["source"] == "SII" and not r["error"] for r in sincronizar(db))
    assert db.query(UFValue).count() == 365 + 9
    assert uf(db, 2026, 11, 30) == 41439.89
    assert uf(db, 2026, 12, 31) == 41678.50
    assert uf(db, 2027, 1, 9) == 41750.95
    assert float(indicators.utm_row_for_period(db, 2026, 12).value) == 72802
    assert float(indicators.utm_row_for_period(db, 2027, 1).value) == 73239
    vigentes = {p.key: float(p.value) for p in db.query(LegalParameter)}
    assert vigentes == {"UF": 41638.31, "UTM": 72802}


def test_repetir_corrige_y_no_duplica(db, red):
    db.add(UFValue(date=date(2026, 12, 31), value=1, source="manual"))
    db.commit()
    sincronizar(db)
    sincronizar(db)
    assert db.query(UFValue).count() == 374
    assert uf(db, 2026, 12, 31) == 41678.50


@pytest.mark.parametrize("cambio", [
    lambda h: "<html>mantención</html>",
    lambda h: h.replace("table_export", "otra"),
    lambda h: h.replace("41.638,31", "4.163.831"),
    lambda h: h.replace("41.638,31", "42.638,31"),
    lambda h: h.replace("41.638,31", ""),
    lambda h: h.replace("41.638,31", "n/d"),
])
def test_pagina_alterada_no_se_guarda(db, red, cambio):
    url = "https://www.sii.cl/valores_y_fechas/uf/uf2026.htm"
    red[url] = cambio(red[url])
    r = sync.sync_indicator(db, "UF")
    assert not r["ok"] and "SII" in r["error"]
    assert db.query(UFValue).filter(UFValue.date <= date(2026, 12, 31)).count() == 0


def test_respaldo_si_el_sii_no_responde(db, red):
    valores = sync.parse_sii_uf(pagina("uf", 2026), 2026)
    del red["https://www.sii.cl/valores_y_fechas/uf/uf2026.htm"]
    red["https://mindicador.cl/api/uf/2026"] = {
        "serie": [{"fecha": f"{d}T03:00:00.000Z", "valor": v} for d, v in valores.items()]}
    r = sync.sync_indicator(db, "UF")
    assert r["ok"] and r["source"] == "mindicador.cl" and "503" in r["error"]
    assert uf(db, 2026, 12, 31) == 41678.50


def test_respaldo_no_pisa_al_sii(db, red):
    sincronizar(db)
    sync._store(db, "UF", {date(2026, 12, 31): 1.0}, "mindicador.cl")
    assert uf(db, 2026, 12, 31) == 41678.50


def test_nomina_usa_uf_de_fin_de_mes_e_ignora_la_enviada(datos, red):
    sincronizar(datos)
    c = como(1)
    r = c.post("/api/payroll/", json={"period_year": 2026, "period_month": 12, "uf_value": 1,
                                      "imm_value": 553553})
    assert r.status_code == 201, r.text
    assert (float(r.json()["uf_value"]), float(r.json()["utm_value"])) == (41678.50, 72802)

    # Un borrador con valores antiguos los toma al calcular
    run = datos.get(PayrollRun, r.json()["id"])
    run.uf_value = 41439.89
    datos.commit()
    assert c.post(f"/api/payroll/{run.id}/calculate").status_code == 200
    datos.refresh(run)
    assert float(run.uf_value) == 41678.50

    # Una nómina aprobada no cambia
    assert c.post("/api/payroll/1/calculate").status_code == 400
    assert float(datos.get(PayrollRun, 1).uf_value) == 40000


def test_sin_valor_publicado_avisa(datos, red):
    c = como(1)
    enero = {"period_year": 2027, "period_month": 1}
    r = c.post("/api/payroll/", json={"period_year": 2026, "period_month": 12})
    assert r.status_code == 409 and "sincronice" in r.json()["detail"]
    sincronizar(datos)
    r = c.post("/api/payroll/", json=enero)
    assert r.status_code == 409 and "Aún no está disponible la UF del 31/01/2027" in r.json()["detail"]
    assert datos.query(PayrollRun).count() == 2
    p = c.get("/api/indicators/period?year=2027&month=1").json()
    assert p["uf"]["value"] is None and p["utm"]["value"] == 73239


def test_finiquito_y_simulador(datos, red):
    c = como(1)
    fin = {"employee_id": 1, "termination_date": "2027-01-05", "termination_cause": "Art. 161 N°1",
           "last_salary": 500000}
    sim = {"liquido_deseado": 800000}
    assert c.post("/api/finiquito/calculate", json=fin).status_code == 409
    assert c.post("/api/payroll/reverse-calculate", json=sim).status_code == 409
    sincronizar(datos)
    r = c.post("/api/finiquito/calculate", json=fin)
    assert r.status_code == 200 and r.json()["breakdown"]["uf_value"] == 41750.95
    assert c.post("/api/payroll/reverse-calculate", json=sim).status_code == 200


def test_estado_visible_y_aviso_de_fallo(datos, red):
    sincronizar(datos)
    estado = como(8).get("/api/indicators/current").json()
    assert estado["uf"]["value"] == 41638.31 and estado["uf"]["source"] == "SII"
    assert estado["uf"]["last_success_at"] and not estado["uf"]["last_attempt_failed"]
    red.clear()
    sincronizar(datos)
    estado = como(8).get("/api/indicators/current").json()
    assert estado["uf"]["last_attempt_failed"] and estado["uf"]["value"] == 41638.31


def test_sincronizar_informa_el_fallo(datos, monkeypatch):
    fallo = [{"code": "UF", "ok": False, "source": None, "error": "SII: x"}]
    monkeypatch.setattr(sync, "sync_all", lambda: fallo)
    r = como(9).post("/api/super/sync-indicators")
    assert r.status_code == 502 and "UF" in r.json()["detail"]

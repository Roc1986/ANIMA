"""Reportes por nómina: cada usuario solo accede a los de su empresa."""
import pathlib

import pytest

from test_dj1887 import env, pagar  # noqa: F401
from routers import reports

RUTAS = ["libro-remuneraciones/{}/pdf", "previred/{}/excel", "previred/{}/txt"]


@pytest.fixture
def generadores(monkeypatch, tmp_path):
    archivo = tmp_path / "reporte"
    archivo.write_text("ok")
    for nombre in ("generate_libro_remuneraciones_pdf", "generate_previred_excel", "generate_previred_txt"):
        monkeypatch.setattr(reports, nombre, lambda **k: str(archivo))


@pytest.mark.parametrize("ruta", RUTAS)
def test_reportes_por_empresa(env, generadores, ruta):  # noqa: F811
    _, user, c = env
    assert c.get("/r/" + ruta.format(101)).status_code == 200
    assert c.get("/r/" + ruta.format(201)).status_code == 404
    user.company_id = None
    assert c.get("/r/" + ruta.format(101)).status_code == 404
    user.role = "super_admin"
    assert c.get("/r/" + ruta.format(201)).status_code == 200


def test_uploads_no_se_publica():
    main = pathlib.Path(__file__).parents[1] / "main.py"
    assert "StaticFiles" not in main.read_text(encoding="utf-8")

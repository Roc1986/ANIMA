"""
Declaración Jurada 1887 (sueldos, art. 42 N°1 LIR) y Certificado N° 6 — SII, AT2027.

Fuentes:
- Instrucciones: sii.cl/declaraciones_juradas/suplemento/2027/instrucciones_dj1887.pdf
- Formato de Registro y Set de Validaciones AT2027: alerce.sii.cl/dior/dej/pdf/
- Factores: sii.cl/valores_y_fechas/correccion_monetaria/correccion2026.htm

La DJ y el certificado usan los mismos montos por trabajador, porque el SII exige que
coincidan exactamente. Los archivos se generan en memoria: contienen RUT y rentas, y
/app/uploads se sirve de forma estática.
"""

import io
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
         "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]

# Factor por mes de pago, por año comercial (columna "Dic" de la tabla de corrección monetaria).
# El formato de columnas es el del AT2027: antes de agregar otro año, revisar que siga vigente.
FACTORES_ACTUALIZACION: Dict[int, List[float]] = {
    2026: [1.050, 1.046, 1.046, 1.036, 1.023, 1.021, 1.022, 1.021, 1.014, 1.010, 1.006, 1.000],
}

COLUMNAS = (
    ["RUT trabajador", "DV", "C3 Renta total neta pagada", "C4 Impuesto único retenido",
     "C5 Mayor retención solicitada", "C8 Renta total no gravada", "C33 Renta total exenta",
     "C9 Rebaja zonas extremas"]
    + [f"C{19 + i} Período {m}" for i, m in enumerate(MESES)]
    + ["C31 N° certificado"]
    + [f"C{37 + i} Ingreso {m} (sin actualizar)" for i, m in enumerate(MESES)]
)

ESTADOS_VALIDOS = ("calculated", "approved", "paid")
HORAS_JORNADA_PARCIAL = 30  # Art. 40 bis Código del Trabajo


class DJ1887Error(Exception):
    """El año no se puede declarar con el formato y los factores disponibles."""


@dataclass
class Mes:
    """Montos nominales (sin actualizar) de un trabajador en un mes."""
    bruto: int = 0          # rentas afectas antes de cotizaciones
    cotizaciones: int = 0
    neta: int = 0
    impuesto: int = 0
    no_gravada: int = 0
    imponible: int = 0
    imponible_con_tope: int = 0
    leyes_sociales: int = 0
    periodo: str = ""


@dataclass
class Trabajador:
    rut: str
    dv: str
    nombre: str
    certificado: int = 0
    meses: List[Mes] = field(default_factory=lambda: [Mes() for _ in range(12)])

    def anual(self, campo: str, factores: Optional[List[float]] = None) -> int:
        """Suma anual. Con factores, redondea mes a mes igual que el Certificado N° 6."""
        if factores is None:
            return sum(getattr(m, campo) for m in self.meses)
        return sum(actualizar(getattr(m, campo), f) for m, f in zip(self.meses, factores))


@dataclass
class DJ1887:
    year: int
    factores: List[float]
    trabajadores: List[Trabajador]
    errores: List[str]
    advertencias: List[str]

    def fila(self, t: Trabajador) -> list:
        f = self.factores
        return (
            [int(t.rut), t.dv, t.anual("neta", f), t.anual("impuesto", f), 0,
             t.anual("no_gravada", f), 0, 0]
            + [m.periodo for m in t.meses]
            + [t.certificado]
            + [m.neta for m in t.meses]
        )

    def totales(self) -> List[tuple]:
        """(código, glosa, monto) de los cuadros que se completan en pantalla en el SII."""
        ts, f = self.trabajadores, self.factores

        def suma(campo, factores=None):
            return sum(t.anual(campo, factores) for t in ts)

        return [
            ("C6", "Renta total neta pagada (sin actualizar)", suma("neta")),
            ("C7", "Impuesto único retenido durante el año (sin actualizar)", suma("impuesto")),
            ("C32", "Impuesto único por rentas accesorias pagadas ene-abr año siguiente", 0),
            ("C10", "Renta total no gravada (sin actualizar)", suma("no_gravada")),
            ("C34", "Renta total exenta (sin actualizar)", 0),
            ("C11", "Rebaja por zonas extremas (sin actualizar)", 0),
            ("C36", "Leyes sociales", suma("leyes_sociales")),
            ("C12", "Total remuneración imponible (actualizada)", suma("imponible", f)),
        ] + [
            (f"C{49 + i}", f"Total ingreso mensual {mes} (sin actualizar)",
             sum(t.meses[i].neta for t in ts))
            for i, mes in enumerate(MESES)
        ] + [
            ("C13", "Renta total neta pagada (actualizada)", suma("neta", f)),
            ("C14", "Impuesto único retenido (actualizado)", suma("impuesto", f)),
            ("C15", "Mayor retención solicitada (actualizada)", 0),
            ("C16", "Renta total no gravada (actualizada)", suma("no_gravada", f)),
            ("C35", "Renta total exenta (actualizada)", 0),
            ("C17", "Rebaja por zonas extremas (actualizada)", 0),
            ("C18", "Total de casos informados", len(ts)),
        ]


def actualizar(monto: int, factor: float) -> int:
    # Aritmética entera para no arrastrar errores de punto flotante en los ,5
    return (monto * round(factor * 1000) + 500) // 1000


def separar_rut(rut: Optional[str]) -> tuple:
    """'12.345.678-k' -> ('12345678', 'K')."""
    limpio = re.sub(r"[^0-9Kk]", "", rut or "").upper()
    return limpio[:-1].lstrip("0"), limpio[-1:]


def rut_valido(cuerpo: str, dv: str) -> bool:
    if not cuerpo.isdigit():
        return False
    suma = sum(int(d) * (2 + i % 6) for i, d in enumerate(reversed(cuerpo)))
    return dv == {11: "0", 10: "K"}.get(11 - suma % 11, str(11 - suma % 11))


def _valor(enum_o_texto) -> str:
    return str(getattr(enum_o_texto, "value", enum_o_texto) or "")


def _pesos(valor) -> int:
    return int(round(float(valor or 0)))


def _es_jornada_parcial(entry, contratos, year: int, mes: int) -> bool:
    if _valor(entry.contract_type) == "part_time":
        return True
    vigentes = [c for c in contratos
                if c.start_date and (c.start_date.year, c.start_date.month) <= (year, mes)]
    if not vigentes:
        return False
    horas = max(vigentes, key=lambda c: c.start_date).weekly_hours
    return bool(horas) and horas <= HORAS_JORNADA_PARCIAL


def construir_dj1887(year: int, runs, entries, employees: Dict, contracts, company) -> DJ1887:
    """Arma la DJ de UNA empresa. `runs` y `entries` deben venir ya filtrados por empresa."""
    if year not in FACTORES_ACTUALIZACION:
        disponibles = ", ".join(str(y) for y in FACTORES_ACTUALIZACION)
        raise DJ1887Error(
            f"La DJ 1887 no está disponible para las rentas {year}: faltan los factores de "
            f"actualización o el formato del SII de ese año. Disponible: {disponibles}."
        )
    factores = FACTORES_ACTUALIZACION[year]
    errores: List[str] = []
    avisos: List[str] = []

    runs_ok = {r.id: r for r in runs if _valor(r.status) in ESTADOS_VALIDOS}
    borradores = sorted({r.period_month for r in runs if _valor(r.status) == "draft"})
    if borradores:
        avisos.append("Nóminas en borrador, no incluidas: "
                      + ", ".join(MESES[m - 1] for m in borradores) + ".")
    faltan = sorted(set(range(1, 13)) - {r.period_month for r in runs_ok.values()} - set(borradores))
    if faltan:
        avisos.append("No hay nómina para: " + ", ".join(MESES[m - 1] for m in faltan) + ".")

    contratos_por_emp = defaultdict(list)
    for c in contracts:
        contratos_por_emp[c.employee_id].append(c)

    # Una línea por RUT: un recontratado puede tener dos fichas (validación SII H226).
    por_rut: Dict[str, Trabajador] = {}
    isapre_exceso, finiquitados, sobre_tope = set(), set(), False

    for e in entries:
        run, emp = runs_ok.get(e.payroll_run_id), employees.get(e.employee_id)
        if not run:
            continue
        if not emp:
            errores.append(f"La nómina de {MESES[run.period_month - 1]} tiene un trabajador sin ficha.")
            continue
        cuerpo, dv = separar_rut(emp.rut)
        t = por_rut.setdefault(cuerpo, Trabajador(cuerpo, dv, emp.full_name))
        m = t.meses[run.period_month - 1]

        neta = max(0, _pesos(e.remuneracion_tributable))
        no_gravada = sum(_pesos(v) for v in (e.bono_colacion, e.bono_movilizacion, e.asignacion_familiar))
        cotizaciones = _pesos(e.total_descuentos_previsionales)
        imponible = _pesos(e.remuneracion_imponible)
        breakdown = e.breakdown or {}
        base_afp = _pesos(breakdown.get("base_afp", imponible))

        m.neta += neta
        m.cotizaciones += cotizaciones
        m.bruto += neta + cotizaciones
        m.impuesto += _pesos(e.impuesto_unico)
        m.no_gravada += no_gravada
        m.imponible += imponible
        m.imponible_con_tope += base_afp
        m.leyes_sociales += cotizaciones + sum(_pesos(v) for v in (
            e.aporte_cesantia_empleador, e.aporte_sis, e.aporte_empleador_afp_reforma,
            e.aporte_seguro_social, e.aporte_mutual_isl))
        sobre_tope = sobre_tope or base_afp < imponible

        if neta or no_gravada:
            term = emp.termination_date
            if term and (term.year, term.month) == (year, run.period_month):
                m.periodo = "F"
            elif m.periodo != "F":
                parcial = _es_jornada_parcial(e, contratos_por_emp[emp.id], year, run.period_month)
                m.periodo = "P" if parcial else "C"

        if emp.termination_date and emp.termination_date.year == year:
            finiquitados.add(t.nombre)
        base_salud = float(breakdown.get("base_salud") or 0)
        if (_valor(e.health_system) == "ISAPRE" and base_salud
                and float(e.descuento_salud or 0) > base_salud * 0.07 + 1):
            isapre_exceso.add(t.nombre)

    # Se omiten quienes no tuvieron ningún ingreso en el año (p. ej. licencia los 12 meses).
    trabajadores = [t for t in por_rut.values() if any(m.periodo for m in t.meses)]
    trabajadores.sort(key=lambda t: (int(t.rut) if t.rut.isdigit() else 0))
    for i, t in enumerate(trabajadores, 1):
        t.certificado = i

    for t in trabajadores:
        quien = f"{t.nombre} ({t.rut}-{t.dv})"
        if not rut_valido(t.rut, t.dv):
            errores.append(f"{quien}: el RUT no es válido.")
        elif int(t.rut) >= 50_000_000:
            errores.append(f"{quien}: el SII solo acepta RUT de personas naturales (menor a 50.000.000).")
        renta, impuesto = t.anual("neta", factores), t.anual("impuesto", factores)
        if renta <= 0:
            errores.append(f"{quien}: la renta neta anual debe ser mayor que cero.")
        elif impuesto > renta * 0.4:
            errores.append(f"{quien}: el impuesto único supera el 40% de la renta neta.")
        if {m.periodo for m in t.meses} <= {"", "F"}:
            avisos.append(f"{quien}: solo tiene meses con sigla F (finiquitado). El formato del SII pide "
                          "al menos un mes C o P; revise la carga.")

    if not trabajadores:
        errores.append("No hay trabajadores con rentas en nóminas calculadas, aprobadas o pagadas.")
    cuerpo_co, dv_co = separar_rut(company.rut if company else None)
    if not rut_valido(cuerpo_co, dv_co):
        errores.append("El RUT de la empresa falta o no es válido. Corríjalo en Configuración.")

    if finiquitados:
        avisos.append("Los montos pagados en finiquitos no están incluidos. Agregue a mano lo que "
                      "corresponda (tributable o no gravado): " + ", ".join(sorted(finiquitados)) + ".")
    if isapre_exceso:
        avisos.append("El plan de Isapre supera el 7% legal y se rebajó completo de la renta tributable. "
                      "Confirme con su contador la renta y el impuesto de: "
                      + ", ".join(sorted(isapre_exceso)) + ".")
    if sobre_tope:
        con_tope = sum(t.anual("imponible_con_tope", factores) for t in trabajadores)
        avisos.append("Hay rentas sobre el tope imponible. C12 se calcula sin tope, porque el SII exige que "
                      "no sea menor que la renta neta (H1894). Con tope sería $"
                      + f"{con_tope:,}".replace(",", ".") + ".")
    avisos.append("El sistema no registra mayor retención (art. 88), rentas exentas, zonas extremas, "
                  "trabajadores agrícolas ni rentas accesorias pagadas entre enero y abril del año "
                  "siguiente: van en cero.")

    return DJ1887(year, factores, trabajadores, errores, avisos)


def generar_csv(dj: DJ1887) -> bytes:
    """CSV del Importador de Datos: solo Sección B, sin títulos, separado por ';'."""
    return "".join(";".join(str(v) for v in dj.fila(t)) + "\r\n" for t in dj.trabajadores).encode("ascii")


def generar_excel(dj: DJ1887, company) -> bytes:
    """Planilla de revisión: detalle, cuadros resumen para digitar en el SII y observaciones."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    negrita = Font(bold=True, color="FFFFFF", size=9)
    fondo = PatternFill("solid", fgColor="2E7D32")

    def hoja(ws, titulos, filas, anchos):
        ws.append(titulos)
        for c in ws[1]:
            c.font, c.fill = negrita, fondo
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for fila in filas:
            ws.append(fila)
        for i, ancho in enumerate(anchos, 1):
            ws.column_dimensions[get_column_letter(i)].width = ancho
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Detalle"
    hoja(ws, ["Trabajador"] + COLUMNAS, [[t.nombre] + dj.fila(t) for t in dj.trabajadores],
         [30, 12, 5] + [16] * 6 + [9] * 12 + [12] + [14] * 12)
    for fila in ws.iter_rows(min_row=2):
        for c in fila[3:]:
            c.number_format = "#,##0"

    ws = wb.create_sheet("Resumen")
    hoja(ws, ["Código", "Concepto", "Monto"], dj.totales(), [10, 70, 20])
    for fila in ws.iter_rows(min_row=2, min_col=3):
        fila[0].number_format = "#,##0"

    ws = wb.create_sheet("Revisión")
    hoja(ws, ["Tipo", "Detalle"],
         [("Empresa", f"{company.name} — RUT {company.rut or 'sin RUT'}"),
          ("Año", f"AT{dj.year + 1}, rentas {dj.year}")]
         + [("ERROR", x) for x in dj.errores] + [("Advertencia", x) for x in dj.advertencias],
         [14, 120])

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def generar_certificado_pdf(dj: DJ1887, t: Trabajador, company) -> bytes:
    """Certificado N° 6 sobre sueldos y otras rentas similares (modelo SII AT2027)."""
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    normal = ParagraphStyle("n", fontSize=9, leading=12)
    derecha = ParagraphStyle("d", parent=normal, alignment=TA_RIGHT)
    titulo = ParagraphStyle("t", fontSize=12, leading=16, alignment=TA_CENTER, fontName="Helvetica-Bold")
    celda = ParagraphStyle("c", fontSize=5.5, leading=6.5, alignment=TA_CENTER, fontName="Helvetica-Bold")
    firma = ParagraphStyle("f", parent=normal, alignment=TA_CENTER)

    def rut(cuerpo, dv):
        return (f"{int(cuerpo):,}".replace(",", ".") if cuerpo.isdigit() else cuerpo) + f"-{dv}"

    def num(v):
        return f"{v:,}".replace(",", ".")

    hoy = date.today()
    empresa = escape(company.name or "")
    ciudad = f"{escape(company.city)}, " if company.city else ""
    encabezados = [
        "Períodos", "Sueldo bruto", "Cotización previsional o de salud de cargo del trabajador",
        "Renta imponible afecta al Impto. Único 2ª Cat.", "Impto. Único retenido",
        "Mayor retención solicitada art. 88 LIR", "Renta total exenta", "Renta total no gravada",
        "Rebaja zonas extremas (D.L. 889)", "Factor actualización",
        "Renta afecta al Impto. Único 2ª Cat.", "Impto. Único retenido",
        "Mayor retención solicitada art. 88 LIR", "Renta total exenta", "Renta total no gravada",
        "Rebaja zonas extremas (D.L. 889)",
    ]
    numeros = ["(1)", "(2)", "(3)", "(2)-(3)=(4)", "(5)", "(6)", "(7)", "(8)", "(9)", "(10)",
               "(4)x(10)=(11)", "(5)x(10)=(12)", "(6)x(10)=(13)", "(7)x(10)=(14)",
               "(8)x(10)=(15)", "(9)x(10)=(16)"]
    filas = [[""] * 10 + ["MONTOS ACTUALIZADOS"] + [""] * 5,
             [Paragraph(h, celda) for h in encabezados], numeros]
    for nombre, m, f in zip(MESES, t.meses, dj.factores):
        filas.append([nombre] + [num(v) for v in (m.bruto, m.cotizaciones, m.neta, m.impuesto, 0, 0, m.no_gravada, 0)]
                     + [f"{f:.3f}".replace(".", ",")]
                     + [num(v) for v in (actualizar(m.neta, f), actualizar(m.impuesto, f), 0, 0,
                                         actualizar(m.no_gravada, f), 0)])
    fs = dj.factores
    filas.append(["Totales"] + [num(v) for v in (
        t.anual("bruto"), t.anual("cotizaciones"), t.anual("neta"), t.anual("impuesto"), 0, 0,
        t.anual("no_gravada"), 0)] + [""] + [num(v) for v in (
            t.anual("neta", fs), t.anual("impuesto", fs), 0, 0, t.anual("no_gravada", fs), 0)])

    tabla = Table(filas, colWidths=[1.75 * cm] + [1.7 * cm] * 15, repeatRows=3)
    tabla.setStyle(TableStyle([
        ("SPAN", (10, 0), (15, 0)),
        ("GRID", (10, 0), (15, 0), 0.4, colors.grey),
        ("GRID", (0, 1), (-1, -1), 0.4, colors.grey),
        ("BACKGROUND", (0, 1), (-1, 2), colors.HexColor("#e8f0fe")),
        ("FONTSIZE", (0, 0), (-1, -1), 6.5),
        ("FONTSIZE", (0, 2), (-1, 2), 5.5),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, 2), "CENTER"),
        ("ALIGN", (1, 3), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
    ]))

    rut_empresa = rut(*separar_rut(company.rut))
    quien_firma = escape(company.legal_rep_name or company.name or "")
    rut_firma = rut(*separar_rut(company.legal_rep_rut)) if company.legal_rep_rut else rut_empresa
    elementos = [
        Paragraph(f"Certificado N° {t.certificado}", derecha),
        Paragraph(f"{ciudad}{hoy.day} de {MESES[hoy.month - 1].lower()} de {hoy.year}", derecha),
        Paragraph(f"<b>Empleador, Habilitado o Pagador:</b> {empresa}", normal),
        Paragraph(f"<b>RUT N°:</b> {rut_empresa}", normal),
        Paragraph(f"<b>Dirección:</b> {escape(company.address or '')}", normal),
        Paragraph("<b>Giro o Actividad:</b> " + "_" * 50, normal),
        Spacer(1, 8),
        Paragraph("CERTIFICADO N° 6 SOBRE SUELDOS Y OTRAS RENTAS SIMILARES", titulo),
        Spacer(1, 6),
        Paragraph(f"El Empleador, Habilitado o Pagador {empresa} certifica que a {escape(t.nombre)}, "
                  f"RUT N° {rut(t.rut, t.dv)}, en su calidad de empleado dependiente, durante el año {dj.year}, "
                  "se le han pagado las rentas que se indican y sobre las cuales se le practicaron las "
                  "retenciones de impuestos que se señalan:", normal),
        Spacer(1, 6), tabla, Spacer(1, 8),
        Paragraph("Se extiende el presente certificado en cumplimiento de la normativa vigente.", normal),
        Spacer(1, 34),
        Paragraph("_" * 45, firma),
        Paragraph(f"{quien_firma} — RUT {rut_firma}", firma),
        Paragraph("Empleador, Habilitado, Pagador o Representante Legal", firma),
    ]
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=1.2 * cm, rightMargin=1.2 * cm,
                      topMargin=1 * cm, bottomMargin=1 * cm,
                      title=f"Certificado N° 6 - AT{dj.year + 1}").build(elementos)
    return out.getvalue()


def generar_certificados_zip(dj: DJ1887, company) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for t in dj.trabajadores:
            z.writestr(f"certificado6_{t.certificado:04d}_{t.rut}-{t.dv}.pdf",
                       generar_certificado_pdf(dj, t, company))
    return out.getvalue()

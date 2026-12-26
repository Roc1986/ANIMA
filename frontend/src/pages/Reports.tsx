import { useEffect, useState } from 'react'
import { payrollApi, reportsApi, formatCLP, MONTHS, downloadBlob } from '../api/client'
import toast from 'react-hot-toast'
import { DocumentArrowDownIcon, ChartBarIcon } from '@heroicons/react/24/outline'
import { SearchableSelect } from '../components/SearchableSelect'
import { useAuth } from '../contexts/AuthContext'

interface PayrollRun {
  id: number
  period_year: number
  period_month: number
  status: string
  company_id?: number
  company_name?: string
}

interface DJ1887Resumen {
  empresa: string
  anio_tributario: number
  errores: string[]
  advertencias: string[]
  totales: { codigo: string; concepto: string; monto: number }[]
}

// Con responseType 'blob' el detalle del error también llega como Blob.
async function errorDetail(err: unknown): Promise<string> {
  const data = (err as { response?: { data?: unknown } })?.response?.data
  try {
    const body = data instanceof Blob ? JSON.parse(await data.text()) : data
    if (typeof body?.detail === 'string') return body.detail
  } catch { /* respuesta sin JSON */ }
  return 'Error al generar reporte'
}

export default function Reports() {
  const [runs, setRuns] = useState<PayrollRun[]>([])
  const [selectedRun, setSelectedRun] = useState<string>('')
  const [selectedYear, setSelectedYear] = useState<string>(String(new Date().getFullYear()))
  const [loading, setLoading] = useState(false)
  const [djCompany, setDjCompany] = useState<string>('')
  const [djResumen, setDjResumen] = useState<DJ1887Resumen | null>(null)
  const { isSuperAdmin } = useAuth()

  useEffect(() => {
    payrollApi.list().then(r => setRuns(r.data)).catch(() => {})
  }, [])

  const handle = async (fn: () => Promise<{ data: Blob }>, filename: string) => {
    setLoading(true)
    try {
      const res = await fn()
      downloadBlob(res.data, filename)
      toast.success('Reporte generado')
    } catch (err) {
      toast.error(await errorDetail(err))
    } finally {
      setLoading(false)
    }
  }

  const revisarDJ = async () => {
    setLoading(true)
    setDjResumen(null)
    try {
      const res = await reportsApi.dj1887Resumen(Number(selectedYear), djCompanyId)
      setDjResumen(res.data)
    } catch (err) {
      toast.error(await errorDetail(err))
    } finally {
      setLoading(false)
    }
  }

  const djCompanyId = djCompany ? Number(djCompany) : undefined
  const djAT = Number(selectedYear) + 1
  const djDisabled = loading || (isSuperAdmin() && !djCompany)
  const djCompanies = [...new Map(
    runs.filter(r => r.company_id).map(r => [r.company_id!, r.company_name || `Empresa ${r.company_id}`])
  )]
  const availableYears = [...new Set(runs.map(r => r.period_year))].sort((a, b) => b - a)
  const selectedRunObj = runs.find(r => String(r.id) === selectedRun)

  return (
    <div className="p-6 max-w-4xl mx-auto">
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">Reportes</h1>
        <p className="text-gray-500 text-sm mt-1">Generación de documentos oficiales y reportes de nóminas</p>
      </div>

      {/* Run selector */}
      <div className="card mb-6">
        <h2 className="font-semibold text-gray-800 mb-3">Seleccionar Nómina</h2>
        <SearchableSelect
          value={selectedRun}
          onChange={v => setSelectedRun(String(v))}
          options={[
            { value: '', label: 'Seleccionar período...' },
            ...runs.map(r => ({ value: r.id, label: `${MONTHS[r.period_month - 1]} ${r.period_year} — ${r.status}` })),
          ]}
        />
      </div>

      {/* Reports per run */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-6">
        <div className="card">
          <h3 className="font-semibold text-gray-800 mb-1">Libro de Remuneraciones</h3>
          <p className="text-sm text-gray-500 mb-4">
            PDF del libro de remuneraciones mensual con todos los empleados.
          </p>
          <button
            disabled={!selectedRun || loading}
            onClick={() => {
              if (!selectedRunObj) return
              handle(
                () => reportsApi.libroPdf(selectedRunObj.id),
                `libro_rem_${selectedRunObj.period_year}_${String(selectedRunObj.period_month).padStart(2,'0')}.pdf`
              )
            }}
            className="btn-primary text-sm"
          >
            <DocumentArrowDownIcon className="w-4 h-4" />
            Descargar PDF
          </button>
        </div>

        <div className="card">
          <h3 className="font-semibold text-gray-800 mb-1">Archivo Previred</h3>
          <p className="text-sm text-gray-500 mb-4">
            Excel para carga masiva en Previred (AFP, Salud, Cesantía).
          </p>
          <button
            disabled={!selectedRun || loading}
            onClick={() => {
              if (!selectedRunObj) return
              handle(
                () => reportsApi.previredExcel(selectedRunObj.id),
                `previred_${selectedRunObj.period_year}_${String(selectedRunObj.period_month).padStart(2,'0')}.xlsx`
              )
            }}
            className="btn-primary text-sm bg-green-700 hover:bg-green-800"
          >
            <DocumentArrowDownIcon className="w-4 h-4" />
            Descargar Excel
          </button>
        </div>
      </div>

      {/* Annual reports */}
      <div className="card mb-6">
        <h2 className="font-semibold text-gray-800 mb-3">Reportes Anuales</h2>
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <label className="label">Año de las rentas</label>
            <SearchableSelect
              value={selectedYear}
              onChange={v => { setSelectedYear(String(v)); setDjResumen(null) }}
              options={
                availableYears.length > 0
                  ? availableYears.map(y => ({ value: y, label: String(y) }))
                  : [{ value: new Date().getFullYear(), label: String(new Date().getFullYear()) }]
              }
            />
          </div>
          {isSuperAdmin() && (
            <div>
              <label className="label">Empresa (DJ1887)</label>
              <SearchableSelect
                value={djCompany}
                onChange={v => { setDjCompany(String(v)); setDjResumen(null) }}
                options={[
                  { value: '', label: 'Seleccionar empresa...' },
                  ...djCompanies.map(([id, name]) => ({ value: id, label: name })),
                ]}
              />
            </div>
          )}
          <button disabled={djDisabled} onClick={revisarDJ} className="btn-secondary text-sm">
            Revisar DJ1887
          </button>
          <button
            disabled={djDisabled}
            onClick={() => handle(
              () => reportsApi.dj1887File('excel', Number(selectedYear), djCompanyId),
              `DJ1887_AT${djAT}_revision.xlsx`
            )}
            className="btn-secondary text-sm"
          >
            <DocumentArrowDownIcon className="w-4 h-4" />
            DJ1887 Excel
          </button>
          <button
            disabled={djDisabled}
            onClick={() => handle(
              () => reportsApi.dj1887File('csv', Number(selectedYear), djCompanyId),
              `DJ1887_AT${djAT}.csv`
            )}
            className="btn-primary text-sm bg-purple-700 hover:bg-purple-800"
          >
            <DocumentArrowDownIcon className="w-4 h-4" />
            DJ1887 CSV (SII)
          </button>
          <button
            disabled={djDisabled}
            onClick={() => handle(
              () => reportsApi.dj1887File('certificados', Number(selectedYear), djCompanyId),
              `certificados6_AT${djAT}.zip`
            )}
            className="btn-secondary text-sm"
          >
            <DocumentArrowDownIcon className="w-4 h-4" />
            Certificados N° 6
          </button>
          <button
            disabled={loading}
            onClick={() => handle(
              () => reportsApi.lreExcel(Number(selectedYear)),
              `LRE_${selectedYear}.xlsx`
            )}
            className="btn-primary text-sm bg-green-700 hover:bg-green-800"
          >
            <DocumentArrowDownIcon className="w-4 h-4" />
            LRE Excel
          </button>
        </div>
        <p className="text-xs text-gray-400 mt-2">
          DJ1887: el CSV es para el Importador de Datos del SII. Las rentas {selectedYear} corresponden al año
          tributario {djAT}. Los totales de "Revisar DJ1887" se digitan en la pantalla del SII.
          LRE: Libro de Remuneraciones Electrónico — 1 fila por trabajador por mes.
        </p>

        {djResumen && (
          <div className="mt-4 border-t pt-4 text-sm">
            <h3 className="font-semibold text-gray-800 mb-2">
              DJ1887 AT{djResumen.anio_tributario} — {djResumen.empresa}
            </h3>
            {djResumen.errores.length > 0 && (
              <ul className="mb-3 p-3 rounded bg-red-50 text-red-700 list-disc list-inside space-y-1">
                {djResumen.errores.map((e, i) => <li key={i}>{e}</li>)}
              </ul>
            )}
            {djResumen.advertencias.length > 0 && (
              <ul className="mb-3 p-3 rounded bg-yellow-50 text-yellow-800 list-disc list-inside space-y-1">
                {djResumen.advertencias.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
            )}
            <table className="w-full text-xs">
              <tbody>
                {djResumen.totales.map(t => (
                  <tr key={t.codigo} className="border-b border-gray-100">
                    <td className="py-1 pr-3 font-mono text-gray-500">{t.codigo}</td>
                    <td className="py-1">{t.concepto}</td>
                    <td className="py-1 text-right font-medium">
                      {t.codigo === 'C18' ? t.monto : formatCLP(t.monto)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Help info */}
      <div className="card bg-blue-50 border-blue-100">
        <div className="flex gap-3">
          <ChartBarIcon className="w-5 h-5 text-blue-600 shrink-0 mt-0.5" />
          <div>
            <h3 className="font-semibold text-blue-800 text-sm mb-2">Información sobre reportes</h3>
            <ul className="text-xs text-blue-700 space-y-1">
              <li>• <strong>Libro de Remuneraciones:</strong> Documento exigido por el Código del Trabajo Art. 62</li>
              <li>• <strong>Previred:</strong> Plataforma de declaración y pago de cotizaciones previsionales</li>
              <li>• <strong>DJ1887:</strong> Declaración Jurada de sueldos y retenciones para el SII (Art. 101 LIR)</li>
              <li>• La DJ1887 solo incluye nóminas en estado "Calculada" o superior</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  )
}

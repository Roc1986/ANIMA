import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import toast from 'react-hot-toast'
import { payrollApi, formatCLP } from '../api/client'

type Alcance = 'empleador' | 'completo'

interface Cambio { nombre: string; antes: number | null; despues: number }
interface Comparacion {
  hay_cambios: boolean
  referencia: Cambio[]
  totales: Cambio[]
  trabajadores: { employee_id: number; nombre: string; cambios: Cambio[] }[]
}

const errorDetail = (e: unknown, fallback: string) =>
  (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail || fallback

const antes = (v: number | null) => (v === null ? 'sin detalle' : formatCLP(v))

/** Antes y después de aplicar las tasas oficiales de Previred a una nómina ya calculada. */
export function PreviredReviewModal({ runId, periodo, onClose, onUpdated }: {
  runId: number
  periodo: string
  onClose: () => void
  onUpdated: () => void
}) {
  const [data, setData] = useState<(Record<Alcance, Comparacion> & { tiene_asientos: boolean }) | null>(null)
  const [error, setError] = useState('')
  const [alcance, setAlcance] = useState<Alcance>('empleador')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    payrollApi.comparePrevired(runId)
      .then(r => setData(r.data))
      .catch(e => setError(errorDetail(e, 'No se pudo comparar la nómina')))
  }, [runId])

  const apply = async () => {
    setSaving(true)
    try {
      const res = await payrollApi.applyPrevired(runId, alcance)
      toast.success(res.data.message)
      onUpdated()
      onClose()
    } catch (e) {
      toast.error(errorDetail(e, 'No se pudo actualizar'))
    } finally {
      setSaving(false)
    }
  }

  const vista = data?.[alcance]
  const distinto = (c: Cambio) => c.antes === null || Math.abs(c.antes - c.despues) >= 0.01

  return createPortal(
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-3xl max-h-[90vh] flex flex-col" role="dialog" aria-modal="true" aria-labelledby="previred-title">
        <div className="p-6 border-b flex justify-between items-start">
          <div>
            <h2 id="previred-title" className="text-lg font-bold">Comparar con Previred — {periodo}</h2>
            <p className="text-sm text-gray-500">Aún no se guarda nada. Los días, horas extra, bonos y descuentos se conservan.</p>
          </div>
          <button onClick={onClose} aria-label="Cerrar" className="text-gray-400 hover:text-gray-600 text-2xl leading-none">&times;</button>
        </div>

        <div className="p-6 space-y-5 overflow-y-auto flex-1 text-sm">
          {error && <p className="bg-red-50 text-red-700 rounded-lg px-3 py-2">{error}</p>}
          {!error && !data && <p className="text-gray-400">Comparando...</p>}
          {vista && data && (
            <>
              <fieldset className="grid sm:grid-cols-2 gap-3">
                <legend className="label">Qué actualizar</legend>
                {([
                  ['empleador', 'Solo aportes del empleador', 'El líquido y los descuentos del trabajador no cambian.'],
                  ['completo', 'Aportes y descuentos', 'Puede cambiar la gratificación, el AFP, el impuesto y el líquido.'],
                ] as const).map(([value, title, help]) => (
                  <label key={value} className={`border rounded-lg p-3 cursor-pointer ${alcance === value ? 'border-blue-600 bg-blue-50' : 'border-gray-200'}`}>
                    <span className="flex items-center gap-2 font-medium text-gray-800">
                      <input type="radio" name="alcance" checked={alcance === value} onChange={() => setAlcance(value)} />
                      {title}
                    </span>
                    <span className="block text-xs text-gray-500 mt-1">{help}</span>
                  </label>
                ))}
              </fieldset>

              {alcance === 'completo' && vista.referencia.some(distinto) && (
                <p className="text-xs text-gray-600">
                  {vista.referencia.filter(distinto).map(r =>
                    `${r.nombre}: $${(r.antes ?? 0).toLocaleString('es-CL')} → $${r.despues.toLocaleString('es-CL')}`).join(' · ')}
                </p>
              )}

              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead>
                    <tr className="border-b text-gray-500 text-xs">
                      <th className="text-left py-2 font-medium">Total de la nómina</th>
                      <th className="text-right py-2 font-medium">En la app</th>
                      <th className="text-right py-2 font-medium">Según Previred</th>
                      <th className="text-right py-2 font-medium">Diferencia</th>
                    </tr>
                  </thead>
                  <tbody>
                    {vista.totales.map(t => (
                      <tr key={t.nombre} className={`border-b border-gray-50 ${distinto(t) ? 'bg-amber-50' : ''}`}>
                        <td className="py-1.5 text-gray-700">{t.nombre}</td>
                        <td className="py-1.5 text-right text-gray-500">{antes(t.antes)}</td>
                        <td className="py-1.5 text-right font-semibold">{formatCLP(t.despues)}</td>
                        <td className="py-1.5 text-right">
                          {t.antes !== null && distinto(t) ? `${t.despues > t.antes ? '+' : '−'}${formatCLP(Math.abs(t.despues - t.antes))}` : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {vista.trabajadores.length > 0 && (
                <details>
                  <summary className="cursor-pointer text-blue-600 text-xs">Ver el detalle de {vista.trabajadores.length} trabajador(es)</summary>
                  <div className="mt-2 space-y-3">
                    {vista.trabajadores.map(w => (
                      <div key={w.employee_id}>
                        <p className="font-medium text-gray-800">{w.nombre}</p>
                        <ul className="text-xs text-gray-600">
                          {w.cambios.map(c => <li key={c.nombre}>{c.nombre}: {antes(c.antes)} → {formatCLP(c.despues)}</li>)}
                        </ul>
                      </div>
                    ))}
                  </div>
                </details>
              )}

              {vista.hay_cambios && alcance === 'completo' && (
                <p className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-3 py-2 text-xs">
                  Use esta opción solo si lo pagado y declarado corresponde a la columna «Según Previred».
                  Si la liquidación ya se entregó, el líquido de la app puede quedar distinto del documento entregado.
                </p>
              )}
              {vista.hay_cambios && data.tiene_asientos && (
                <p className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-3 py-2 text-xs">
                  Esta nómina ya tiene asientos contables. No se modifican solos: revíselos después de actualizar.
                </p>
              )}
              {!vista.hay_cambios && <p className="bg-green-50 text-green-800 rounded-lg px-3 py-2">Coincide con las tasas de Previred. No hay nada que actualizar.</p>}
            </>
          )}
        </div>

        <div className="p-6 border-t flex justify-end gap-3">
          <button onClick={onClose} className="btn-secondary">Cerrar</button>
          {vista?.hay_cambios && (
            <button onClick={apply} disabled={saving} className="btn-primary">
              {saving ? 'Actualizando...' : alcance === 'empleador' ? 'Actualizar aportes' : 'Actualizar aportes y descuentos'}
            </button>
          )}
        </div>
      </div>
    </div>,
    document.body,
  )
}

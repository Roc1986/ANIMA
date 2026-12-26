import { useEffect, useState } from 'react'
import toast from 'react-hot-toast'
import { previredRatesApi, PreviredRates, formatCLP, MONTHS } from '../api/client'

const AFP_LABELS: Record<string, string> = { Planvital: 'PlanVital', Model: 'Modelo' }
const pct = (v: number) => `${v.toLocaleString('es-CL', { minimumFractionDigits: 2 })}%`

type NumericKey = Exclude<keyof PreviredRates, 'afp' | 'editada'>
const FIELDS: [NumericKey, string][] = [
  ['sis', 'SIS %'],
  ['expectativa_vida', 'Expectativa de vida %'],
  ['rentabilidad_protegida', 'Rentabilidad protegida %'],
  ['capitalizacion_empleador', 'AFP cargo empleador %'],
  ['imm', 'Ingreso mínimo $'],
  ['tope_afp_uf', 'Tope AFP (UF)'],
  ['tope_afc_uf', 'Tope cesantía (UF)'],
  ['cesantia_trabajador', 'Cesantía trabajador %'],
  ['cesantia_empleador_indefinido', 'Cesantía empleador, indefinido %'],
  ['cesantia_empleador_plazo_fijo', 'Cesantía empleador, plazo fijo %'],
  ['cesantia_empleador_11_anos', 'Cesantía empleador, 11 años o más %'],
]

/** Tabla mensual de Previred. Las nóminas toman de aquí todas las tasas. */
export function PreviredRatesCard({ onSaved }: { onSaved: () => void }) {
  const [rates, setRates] = useState<PreviredRates[]>([])
  const [aviso, setAviso] = useState<string | null>(null)
  const [form, setForm] = useState<PreviredRates | null>(null)
  const [isNew, setIsNew] = useState(false)
  const [saving, setSaving] = useState(false)

  const load = () => previredRatesApi.list()
    .then(({ data }) => { setRates(data.meses); setAviso(data.aviso) })
    .catch(() => toast.error('No se pudieron cargar las tasas de Previred'))
  useEffect(() => { load() }, [])

  const addMonth = () => {
    const last = rates[0]
    setIsNew(true)
    setForm({ ...last, afp: { ...last.afp }, year: last.month === 12 ? last.year + 1 : last.year, month: last.month % 12 + 1 })
  }

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!form) return
    setSaving(true)
    try {
      await previredRatesApi.save(form)
      toast.success('Tasas guardadas')
      setForm(null)
      await load()
      onSaved()
    } catch {
      toast.error('No se pudo guardar. Revise que los valores sean los del PDF.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="card mb-8">
      <div className="flex items-center justify-between gap-4 mb-4">
        <div>
          <h2 className="font-semibold text-gray-800">Tasas Previred por mes</h2>
          <p className="text-xs text-gray-400 mt-0.5">
            Las nóminas usan las tasas de su mes. Cárguelas desde el PDF «Indicadores Previsionales» que publica Previred.
          </p>
        </div>
        {rates.length > 0 && !form && <button onClick={addMonth} className="btn-primary text-xs shrink-0">Agregar mes</button>}
      </div>

      {aviso && <p className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg px-3 py-2 text-sm mb-4">{aviso}</p>}

      {form && (
        <form onSubmit={save} className="bg-gray-50 rounded-lg p-4 mb-4">
          <p className="font-medium text-gray-800 mb-1">Remuneraciones de {MONTHS[form.month - 1]} {form.year}</p>
          {isNew && <p className="text-xs text-gray-500 mb-3">Vienen copiadas las del mes anterior. Cambie las que sean distintas en el PDF.</p>}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 items-end">
            {FIELDS.map(([key, label]) => (
              <label key={key} className="text-xs text-gray-600">
                {label}
                <input type="number" step="any" min={0} required className="input mt-1" value={form[key]}
                  onChange={e => setForm({ ...form, [key]: e.target.valueAsNumber })} />
              </label>
            ))}
          </div>
          <p className="text-xs font-medium text-gray-600 mt-4 mb-2">AFP, cargo del trabajador %</p>
          <div className="grid grid-cols-3 md:grid-cols-7 gap-3">
            {Object.entries(form.afp).map(([name, value]) => (
              <label key={name} className="text-xs text-gray-600">
                {AFP_LABELS[name] || name}
                <input type="number" step="any" min={5} max={20} required className="input mt-1" value={value}
                  onChange={e => setForm({ ...form, afp: { ...form.afp, [name]: e.target.valueAsNumber } })} />
              </label>
            ))}
          </div>
          <div className="flex justify-end gap-3 mt-4">
            <button type="button" onClick={() => setForm(null)} className="btn-secondary text-sm">Cancelar</button>
            <button type="submit" disabled={saving} className="btn-primary text-sm">{saving ? 'Guardando...' : 'Guardar tasas'}</button>
          </div>
        </form>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-sm whitespace-nowrap">
          <thead>
            <tr className="border-b text-left text-xs text-gray-500">
              {['Mes', 'SIS', 'Exp. vida', 'Rent. protegida', 'Ingreso mínimo', 'Tope AFP', 'Tope cesantía', ''].map(h =>
                <th key={h} className="pb-2 pr-4 font-medium">{h}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-50">
            {rates.map(r => (
              <tr key={`${r.year}-${r.month}`}>
                <td className="py-2 pr-4 text-gray-800">
                  {MONTHS[r.month - 1]} {r.year}
                  {r.editada && <span className="badge-gray text-xs ml-2">Ingresada a mano</span>}
                </td>
                <td className="py-2 pr-4">{pct(r.sis)}</td>
                <td className="py-2 pr-4">{pct(r.expectativa_vida)}</td>
                <td className="py-2 pr-4">{r.rentabilidad_protegida ? pct(r.rentabilidad_protegida) : '—'}</td>
                <td className="py-2 pr-4">{formatCLP(r.imm)}</td>
                <td className="py-2 pr-4">{r.tope_afp_uf.toLocaleString('es-CL')} UF</td>
                <td className="py-2 pr-4">{r.tope_afc_uf.toLocaleString('es-CL')} UF</td>
                <td className="py-2 text-right">
                  <button onClick={() => { setIsNew(false); setForm({ ...r, afp: { ...r.afp } }) }} className="text-xs text-blue-600 hover:text-blue-800">Ver / editar</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

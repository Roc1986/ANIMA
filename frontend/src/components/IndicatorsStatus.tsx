import { CurrentIndicator } from '../api/client'

const formatDate = (iso: string) => iso.split('-').reverse().join('/')
const formatValue = (v: number) => `$${v.toLocaleString('es-CL', { maximumFractionDigits: 2 })}`

/** Valor vigente, fuente y última actualización de UF y UTM. */
export function IndicatorsStatus({ uf, utm }: { uf: CurrentIndicator; utm: CurrentIndicator }) {
  return (
    <div className="space-y-2 text-xs">
      {[{ name: 'UF', data: uf }, { name: 'UTM', data: utm }].map(({ name, data }) => (
        <div key={name}>
          {data.value !== null ? (
            <p className="text-gray-500">
              <span className="font-semibold text-gray-700">{name} {formatValue(data.value)}</span>
              {data.date && ` · vigente desde ${formatDate(data.date)}`} · Fuente: {data.source}
              {data.last_success_at && ` · Actualizada el ${new Date(data.last_success_at).toLocaleString('es-CL', { dateStyle: 'short', timeStyle: 'short' })}`}
            </p>
          ) : (
            <p className="text-red-700 bg-red-50 rounded px-2 py-1">{data.error}</p>
          )}
          {data.last_attempt_failed && (
            <p className="text-yellow-800 bg-yellow-50 rounded px-2 py-1 mt-1">
              El último intento de actualizar la {name} falló. Se volverá a intentar automáticamente.
            </p>
          )}
        </div>
      ))}
    </div>
  )
}

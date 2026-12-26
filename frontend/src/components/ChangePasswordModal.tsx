import { FormEvent, useState } from 'react'
import { createPortal } from 'react-dom'
import toast from 'react-hot-toast'
import { authApi } from '../api/client'

const MIN_LENGTH = 10

export function ChangePasswordModal({ onClose }: { onClose: () => void }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeat, setRepeat] = useState('')
  const [saving, setSaving] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (next.length < MIN_LENGTH) return toast.error(`Use al menos ${MIN_LENGTH} caracteres`)
    if (next !== repeat) return toast.error('Las contraseñas nuevas no coinciden')
    setSaving(true)
    try {
      await authApi.changePassword(current, next)
      toast.success('Contraseña actualizada')
      onClose()
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
      toast.error(typeof detail === 'string' ? detail : 'No se pudo cambiar la contraseña')
    } finally {
      setSaving(false)
    }
  }

  const fields = [
    { id: 'pw-current', label: 'Contraseña actual', value: current, set: setCurrent, auto: 'current-password' },
    { id: 'pw-new', label: 'Contraseña nueva', value: next, set: setNext, auto: 'new-password' },
    { id: 'pw-repeat', label: 'Repetir contraseña nueva', value: repeat, set: setRepeat, auto: 'new-password' },
  ]

  // Portal: la barra lateral crea su propio contexto de apilamiento.
  return createPortal(
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <form onSubmit={submit} className="bg-white rounded-xl shadow-xl p-6 w-full max-w-sm space-y-4">
        <h2 className="text-lg font-semibold text-gray-900">Cambiar contraseña</h2>
        {fields.map(f => (
          <div key={f.id}>
            <label htmlFor={f.id} className="label">{f.label}</label>
            <input
              id={f.id}
              type="password"
              required
              autoComplete={f.auto}
              className="input"
              value={f.value}
              onChange={e => f.set(e.target.value)}
            />
          </div>
        ))}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="btn-secondary text-sm">Cancelar</button>
          <button type="submit" disabled={saving} className="btn-primary text-sm">Guardar</button>
        </div>
      </form>
    </div>,
    document.body,
  )
}

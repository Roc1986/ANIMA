import axios from 'axios'

const API_URL = import.meta.env.VITE_API_URL || ''

export const api = axios.create({
  baseURL: API_URL,
  headers: { 'Content-Type': 'application/json' },
})

// Attach token from localStorage
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// Handle 401 - redirect to login
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('access_token')
      localStorage.removeItem('user')
      window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

// --- Auth ---
export const authApi = {
  login: (email: string, password: string) =>
    api.post('/api/auth/login', { email, password }),
  me: () => api.get('/api/auth/me'),
  seedAdmin: () => api.post('/api/auth/seed-admin'),
  changePassword: (current_password: string, new_password: string) =>
    api.post('/api/auth/change-password', { current_password, new_password }),
  listUsers: () => api.get('/api/auth/users'),
}

// --- Super Admin ---
export const superAdminApi = {
  dashboard: () => api.get('/api/super/dashboard'),
  listCompanies: () => api.get('/api/super/companies'),
  createCompany: (data: unknown) => api.post('/api/super/companies', data),
  updateCompany: (id: number, data: unknown) => api.put(`/api/super/companies/${id}`, data),
  deactivateCompany: (id: number) => api.delete(`/api/super/companies/${id}`),
  companyStats: (id: number) => api.get(`/api/super/companies/${id}/stats`),
  createCompanyAdmin: (companyId: number, data: unknown) =>
    api.post(`/api/super/companies/${companyId}/admin`, data),
  listGlobalParams: () => api.get('/api/super/global-params'),
  updateGlobalParam: (key: string, data: { value: number; description?: string; source?: string }) =>
    api.put(`/api/super/global-params/${key}`, data),
  syncIndicators: () => api.post('/api/super/sync-indicators'),
  deletePayrollData: (companyId: number) =>
    api.delete(`/api/super/companies/${companyId}/payroll-data`),
  seedContracts: (companyId: number) =>
    api.post(`/api/super/companies/${companyId}/seed-contracts`),
}

// --- Employees ---
export const employeesApi = {
  list: (params?: Record<string, unknown>) =>
    api.get('/api/employees/', { params }),
  get: (id: number) => api.get(`/api/employees/${id}`),
  create: (data: unknown) => api.post('/api/employees/', data),
  update: (id: number, data: unknown) => api.put(`/api/employees/${id}`, data),
  deactivate: (id: number) => api.delete(`/api/employees/${id}`),
  terminate: (id: number, data: { termination_date: string; termination_reason: string }) =>
    api.post(`/api/employees/${id}/terminate`, data),
  contracts: (id: number) => api.get(`/api/employees/${id}/contracts`),
}

// --- Payroll ---
export const payrollApi = {
  list: (params?: { company_id?: number }) => api.get('/api/payroll/', { params }),
  create: (data: unknown) => api.post('/api/payroll/', data),
  get: (id: number) => api.get(`/api/payroll/${id}`),
  calculate: (id: number) => api.post(`/api/payroll/${id}/calculate`),
  addEntry: (id: number, data: unknown) => api.post(`/api/payroll/${id}/entry`, data),
  approve: (id: number) => api.post(`/api/payroll/${id}/approve`),
  reopen: (id: number) => api.post(`/api/payroll/${id}/reopen`),
  getLiquidacionPdf: (runId: number, entryId: number) =>
    api.get(`/api/payroll/${runId}/entry/${entryId}/pdf`, { responseType: 'blob' }),
  downloadAllLiquidacionesZip: (runId: number) =>
    api.get(`/api/payroll/${runId}/liquidaciones/zip`, { responseType: 'blob' }),
  sendLiquidacionEmail: (runId: number, entryId: number) =>
    api.post(`/api/payroll/${runId}/entry/${entryId}/send-email`),
  sendAllLiquidacionesEmails: (runId: number) =>
    api.post(`/api/payroll/${runId}/send-all-emails`),
  reverseCalculate: (data: {
    liquido_deseado: number
    afp: string
    health_system: string
    contract_type: string
    isapre_monthly_amount: number
  }) => api.post('/api/payroll/reverse-calculate', data),
  iuscTable: (utmValue?: number) =>
    api.get('/api/payroll/iusc-table', { params: { utm_value: utmValue } }),
  updateParams: (id: number, data: { imm_value?: number; uf_value?: number; utm_value?: number }) =>
    api.patch(`/api/payroll/${id}/params`, data),
  comparePrevired: (id: number) => api.get(`/api/payroll/${id}/tasas-previred`),
  applyPrevired: (id: number, alcance: 'empleador' | 'completo') =>
    api.post(`/api/payroll/${id}/tasas-previred`, { alcance }),
}

// --- Attendance ---
export const attendanceApi = {
  list: (params?: Record<string, unknown>) =>
    api.get('/api/attendance/', { params }),
  create: (data: unknown) => api.post('/api/attendance/', data),
  bulkCreate: (records: unknown[]) =>
    api.post('/api/attendance/bulk', { records }),
  update: (id: number, data: unknown) => api.put(`/api/attendance/${id}`, data),
  delete: (id: number) => api.delete(`/api/attendance/${id}`),
  summary: (employeeId: number, year: number, month: number) =>
    api.get(`/api/attendance/summary/${employeeId}`, { params: { year, month } }),
  bulkPeriod: (data: { employee_id: number; start_date: string; end_date: string; regular_hours?: number }) =>
    api.post('/api/attendance/bulk-period', data),
}

// --- Documents ---
export const documentsApi = {
  list: (params?: Record<string, unknown>) =>
    api.get('/api/documents/', { params }),
  download: (id: number) =>
    api.get(`/api/documents/${id}/download`, { responseType: 'blob' }),
  delete: (id: number) => api.delete(`/api/documents/${id}`),
  upload: (
    employeeId: number,
    file: File,
    documentType: string,
    title: string,
    periodYear?: number,
    periodMonth?: number,
  ) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post('/api/documents/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      params: {
        employee_id: employeeId,
        document_type: documentType,
        title,
        ...(periodYear ? { period_year: periodYear } : {}),
        ...(periodMonth ? { period_month: periodMonth } : {}),
      },
    })
  },
}

// --- Reports ---
export const reportsApi = {
  dashboardStats: () => api.get('/api/reports/dashboard/stats'),
  libroPdf: (runId: number) =>
    api.get(`/api/reports/libro-remuneraciones/${runId}/pdf`, { responseType: 'blob' }),
  previredExcel: (runId: number) =>
    api.get(`/api/reports/previred/${runId}/excel`, { responseType: 'blob' }),
  previredTxt: (runId: number) =>
    api.get(`/api/reports/previred/${runId}/txt`, { responseType: 'blob' }),
  dj1887Resumen: (year: number, companyId?: number) =>
    api.get(`/api/reports/dj1887/${year}/resumen`, { params: { company_id: companyId } }),
  dj1887File: (kind: 'excel' | 'csv' | 'certificados', year: number, companyId?: number) =>
    api.get(`/api/reports/dj1887/${year}/${kind}`, {
      responseType: 'blob',
      params: { company_id: companyId },
    }),
  lreExcel: (year: number) =>
    api.get(`/api/reports/lre/${year}/excel`, { responseType: 'blob' }),
}

// --- AI Legal ---
export const aiLegalApi = {
  getParameters: () => api.get('/api/ai-legal/parameters'),
  seedParameters: () => api.post('/api/ai-legal/parameters/seed'),
  updateParameter: (key: string, data: unknown) =>
    api.put(`/api/ai-legal/parameters/${key}`, data),
  analyze: (query: string) =>
    api.post('/api/ai-legal/analyze', null, { params: { query } }),
  getAuditLog: () => api.get('/api/ai-legal/audit-log'),
  getLegalSummary: () => api.get('/api/ai-legal/analyze', { params: { query: 'resumen cambios 2024-2025' } }),
}

// --- Warning Letters ---
export const warningLettersApi = {
  list: (params?: Record<string, unknown>) =>
    api.get('/api/warning-letters/', { params }),
  get: (id: number) => api.get(`/api/warning-letters/${id}`),
  create: (data: unknown) => api.post('/api/warning-letters/', data),
  delete: (id: number) => api.delete(`/api/warning-letters/${id}`),
  downloadPdf: (id: number) =>
    api.get(`/api/warning-letters/${id}/pdf`, { responseType: 'blob' }),
}

// --- Finiquito ---
export const finiquitoApi = {
  calculate: (data: unknown) => api.post('/api/finiquito/calculate', data),
  generatePdf: (data: unknown) =>
    api.post('/api/finiquito/generate-pdf', data, { responseType: 'blob' }),
  confirm: (data: unknown) => api.post('/api/finiquito/confirm', data),
  afcEstimate: (employeeId: number, terminationDate?: string) =>
    api.get(`/api/finiquito/afc-estimate/${employeeId}`, { params: terminationDate ? { termination_date: terminationDate } : {} }),
  lastImponible: (employeeId: number) =>
    api.get(`/api/finiquito/last-imponible/${employeeId}`),
}

// --- Company ---
export const companyApi = {
  get: () => api.get('/api/company/'),
  update: (data: unknown) => api.put('/api/company/', data),
  uploadLogo: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return api.post('/api/company/logo', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  getLogo: () => api.get('/api/company/logo', { responseType: 'blob' }),
}

// --- Vacations ---
export const vacationsApi = {
  list: () => api.get('/api/vacations/'),
  getEmployee: (employeeId: number) => api.get(`/api/vacations/${employeeId}`),
  getBalance: (employeeId: number) => api.get(`/api/vacations/${employeeId}/balance`),
  listRequests: (params?: Record<string, unknown>) => api.get('/api/vacations/requests', { params }),
  createRequest: (data: unknown) => api.post('/api/vacations/requests', data),
  approveRequest: (id: number, data?: unknown) => api.put(`/api/vacations/requests/${id}/approve`, data || {}),
  rejectRequest: (id: number, data: unknown) => api.put(`/api/vacations/requests/${id}/reject`, data),
  getCertificatePdf: (employeeId: number) =>
    api.get(`/api/vacations/${employeeId}/pdf`, { responseType: 'blob' }),
}

// --- Contracts ---
export const contractsApi = {
  list: (params?: Record<string, unknown>) => api.get('/api/contracts/', { params }),
  get: (id: number) => api.get(`/api/contracts/${id}`),
  create: (data: unknown) => api.post('/api/contracts/', data),
  update: (id: number, data: unknown) => api.put(`/api/contracts/${id}`, data),
  delete: (id: number) => api.delete(`/api/contracts/${id}`),
  downloadPdf: (id: number) =>
    api.get(`/api/contracts/${id}/pdf`, { responseType: 'blob' }),
  expiringSoon: (days?: number) =>
    api.get('/api/contracts/expiring-soon', { params: { days: days ?? 30 } }),
}

export const accountingApi = {
  listAccounts: () => api.get('/api/accounting/accounts'),
  updateAccount: (id: number, data: { code: string; name: string }) =>
    api.put(`/api/accounting/accounts/${id}`, data),
  listJournal: () => api.get('/api/accounting/journal'),
  getJournalEntry: (id: number) => api.get(`/api/accounting/journal/${id}`),
  generateProvision: (runId: number) =>
    api.post(`/api/accounting/journal/provision/${runId}`),
  generatePagoCotizaciones: (runId: number) =>
    api.post(`/api/accounting/journal/pago-cotizaciones/${runId}`),
  createManualEntry: (data: unknown) => api.post('/api/accounting/journal/manual', data),
  deleteJournalEntry: (id: number) => api.delete(`/api/accounting/journal/${id}`),
}

export const ufValuesApi = {
  list: () => api.get('/api/uf-values/'),
  forDate: (date: string) => api.get('/api/uf-values/for-date', { params: { query_date: date } }),
  create: (data: { date: string; value: number; source?: string }) => api.post('/api/uf-values/', data),
  delete: (id: number) => api.delete(`/api/uf-values/${id}`),
  seed: () => api.post('/api/uf-values/seed'),
}

export const immValuesApi = {
  list: () => api.get('/api/imm-values/'),
  forDate: (date: string) => api.get('/api/imm-values/for-date', { params: { query_date: date } }),
  create: (data: { date: string; value: number; source?: string }) => api.post('/api/imm-values/', data),
  delete: (id: number) => api.delete(`/api/imm-values/${id}`),
  seed: () => api.post('/api/imm-values/seed'),
}

export const utmValuesApi = {
  list: () => api.get('/api/utm-values/'),
  forDate: (date: string) => api.get('/api/utm-values/for-date', { params: { query_date: date } }),
  create: (data: { date: string; value: number; source?: string }) => api.post('/api/utm-values/', data),
  delete: (id: number) => api.delete(`/api/utm-values/${id}`),
  seed: () => api.post('/api/utm-values/seed'),
}

// Helper to download blob
export function downloadBlob(blob: Blob, filename: string) {
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  window.URL.revokeObjectURL(url)
}

// Format CLP
export function formatCLP(value: number | string): string {
  const n = Math.round(typeof value === 'string' ? parseFloat(value) : value)
  return new Intl.NumberFormat('es-CL', { style: 'currency', currency: 'CLP', minimumFractionDigits: 0, maximumFractionDigits: 0 }).format(n)
}

export const MONTHS = [
  'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
  'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'
]

// --- Indicadores (UF / UTM) ---
export interface Indicator {
  value: number | null
  date: string | null
  source: string | null
  error: string | null
}

export interface CurrentIndicator extends Indicator {
  last_success_at: string | null
  last_attempt_failed: boolean
}

export interface CurrentIndicators {
  uf: CurrentIndicator
  utm: CurrentIndicator
  imm: number
  tope_afp_uf: number
  tope_afc_uf: number
  aviso_tasas: string | null
}

export interface PeriodIndicators { uf: Indicator; utm: Indicator; imm: number; aviso_tasas: string | null }

export const indicatorsApi = {
  current: () => api.get<CurrentIndicators>('/api/indicators/current'),
  period: (year: number, month: number) =>
    api.get<PeriodIndicators>('/api/indicators/period', { params: { year, month } }),
}

// --- Tasas mensuales de Previred ---
export interface PreviredRates {
  year: number
  month: number
  sis: number
  expectativa_vida: number
  rentabilidad_protegida: number
  capitalizacion_empleador: number
  afp: Record<string, number>
  tope_afp_uf: number
  tope_afc_uf: number
  imm: number
  cesantia_trabajador: number
  cesantia_empleador_indefinido: number
  cesantia_empleador_plazo_fijo: number
  cesantia_empleador_11_anos: number
  editada: boolean
}

export const previredRatesApi = {
  list: () => api.get<{ meses: PreviredRates[]; aviso: string | null }>('/api/previred-rates/'),
  save: (r: PreviredRates) => api.put(`/api/previred-rates/${r.year}/${r.month}`, r),
}

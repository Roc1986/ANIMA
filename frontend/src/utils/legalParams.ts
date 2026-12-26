// Valores que la app toma del SII o de la tabla mensual de Previred: no se editan uno a uno.
const AUTOMATIC = /^(UF|UTM|uf_value|utm_value|IMM|IMM_VALUE|imm_value|SIS_EMPLEADOR|AFP_\w+|TOPE_IMPONIBLE_\w+|CESANTIA_\w+)$/

export const isAutomaticParam = (key: string) => AUTOMATIC.test(key)

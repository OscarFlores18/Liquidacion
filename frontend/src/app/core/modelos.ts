/** Lo que devuelve la API (backend/app/main.py y calculo.py). */

export type Sistema = 'agip' | 'arba' | 'arca';

export interface Cuenta {
  usuario: string;
  cargada: boolean;
}

export interface JurisdiccionCliente {
  codigo: number;
  coeficiente: number;
  alicuota: number;
}

/** Responsable Inscripto o Monotributista. */
export type Categoria = 'ri' | 'mono';

export interface DatosCliente {
  nombre: string;
  cuit: string;
  categoria?: Categoria;
  jurisdicciones: JurisdiccionCliente[];
}

export interface Cliente extends DatosCliente {
  id: string;
  claves: Record<Sistema, Cuenta>;
}

export interface Clientes {
  clientes: Cliente[];
  xubio: Cuenta;
}

export interface Resumen {
  id: string;
  cliente: string;
  cuit: string;
  periodo: string;
  vencimiento: string | null;
  modificada: string;
  base: number;
  iibb_a_pagar: number;
  iibb_a_favor: number;
  iva_a_pagar: number;
  iva_a_favor: number;
  pendientes: number;
}

export interface Jurisdiccion extends JurisdiccionCliente {
  ajuste_base: number;
  saldo_anterior: number;
}

export interface Manual {
  categoria?: Categoria;
  jurisdicciones: Jurisdiccion[];
  transporte: { base: number; alicuota: number };
  iva: { ajuste_cf: number; saldo_tecnico: number; saldo_libre: number; compensaciones: number };
  vencimiento: string | null;
  fecha_pago: string | null;
}

export interface TotalLibro {
  cantidad: number;
  por_alicuota: { alicuota: string; neto: number; iva: number; total: number }[];
  neto: number;
  iva: number;
  no_gravado: number;
  total: number;
}

export interface TotalesIibb {
  coeficiente: number;
  imponible: number;
  base_transporte: number;
  neto: number;
  impuesto: number;
  adicional: number;
  retenciones: number;
  percepciones: number;
  recaudaciones: number;
  saldo_anterior: number;
  a_pagar: number;
  a_favor: number;
  interes: number;
}

export interface FilaIibb extends TotalesIibb {
  codigo: number;
  nombre: string;
}

export interface Asiento {
  filas: { cuenta: string; detalle: string; debe: number; haber: number }[];
  debe: number;
  haber: number;
  balancea: boolean;
}

export interface Movimiento {
  fecha: string;
  nombre: string;
  numero: string;
  cuit: string;
  importe: number;
}

export interface Cruce {
  titulo: string;
  total_organismo: number;
  total_xubio: number;
  diferencia: number;
  coinciden: number;
  solo_xubio: Movimiento[];
  solo_organismo: Movimiento[];
}

export interface Control {
  nivel: 'ok' | 'aviso' | 'error';
  titulo: string;
  detalle: string;
}

export interface Resultado {
  /** De IIBB: el neto gravado, o el total si es monotributista. */
  base: number;
  ventas: TotalLibro;
  compras: TotalLibro;
  iibb: { filas: FilaIibb[]; total: TotalesIibb; dias_mora: number };
  iva: {
    debito: number;
    credito: number;
    subtotal: number;
    percepciones: number;
    retenciones: number;
    primer_parrafo: number;
    segundo_parrafo: number;
    a_pagar: number;
    saldo_tecnico: number;
    saldo_libre: number;
  };
  asiento_iibb: Asiento;
  asiento_iva: Asiento;
  cruces: Cruce[];
  controles: Control[];
}

export interface ArchivoClase {
  clase: string;
  titulo: string;
  cargado: { nombre: string; cantidad: number; cargado: string } | null;
}

export interface Liquidacion extends Manual {
  id: string;
  cliente_id: string;
  cliente: string;
  cuit: string;
  periodo: string;
  archivos: ArchivoClase[];
  avisos: { archivo: string; texto: string }[];
  saldos_previos: { iibb: Record<string, number>; saldo_tecnico: number; saldo_libre: number } | null;
  resultado: Resultado;
  /** Archivos de la última carga que no hacían falta. */
  omitidos: string[];
}

export interface Descarga {
  activa: boolean;
  liquidacion: string | null;
  sitios: { clave: string; nombre: string; estado: 'pendiente' | 'procesando' | 'ok' | 'error' | 'cancelado'; detalle: string }[];
  registro: { hora: string; texto: string }[];
}

export const JURISDICCIONES: readonly (readonly [number, string])[] = [
  [901, 'CABA'], [902, 'Buenos Aires'], [903, 'Catamarca'], [904, 'Córdoba'], [905, 'Corrientes'], [906, 'Chaco'],
  [907, 'Chubut'], [908, 'Entre Ríos'], [909, 'Formosa'], [910, 'Jujuy'], [911, 'La Pampa'], [912, 'La Rioja'],
  [913, 'Mendoza'], [914, 'Misiones'], [915, 'Neuquén'], [916, 'Río Negro'], [917, 'Salta'], [918, 'San Juan'],
  [919, 'San Luis'], [920, 'Santa Cruz'], [921, 'Santa Fe'], [922, 'Santiago del Estero'], [923, 'Tierra del Fuego'],
  [924, 'Tucumán'],
];

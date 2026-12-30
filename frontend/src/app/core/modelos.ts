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
  /** Sin coeficiente hasta la declaración anual: tributa por lo vendido en esa provincia. */
  nueva?: boolean;
  /** Desde cuándo, si lo dijo el padrón (AAAA-MM). */
  alta?: string | null;
  /** Lo que se le suma o resta al impuesto. Sin lista: no se contestó; vacía: no tiene. */
  variables?: Variable[] | null;
}

/** Un porcentaje que se le suma o se le resta al impuesto de una jurisdicción. */
export interface Variable {
  signo: 'suma' | 'resta';
  porcentaje: number;
  sobre: 'impuesto' | 'base';
  motivo: string;
}

/** Responsable Inscripto o Monotributista. */
export type Categoria = 'ri' | 'mono';

export interface DatosCliente {
  nombre: string;
  cuit: string;
  categoria?: Categoria;
  /** Si le hacen retenciones de tarjetas: el Excel lleva la hoja «Sirtac». */
  sirtac?: boolean;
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
  cliente_id: string;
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
  /** El color: rojo si falta un archivo o hay un error, amarillo si hay algo para revisar, verde si no. */
  estado: Control['nivel'];
  problemas: Pick<Control, 'nivel' | 'titulo'>[];
  /** Cuántos archivos obligatorios faltan. */
  faltan: number;
}

export interface Jurisdiccion extends JurisdiccionCliente {
  ajuste_base: number;
  saldo_anterior: number;
}

export interface Manual {
  categoria?: Categoria;
  sirtac?: boolean;
  jurisdicciones: Jurisdiccion[];
  transporte: { base: number; alicuota: number };
  iva: { ajuste_cf: number; saldo_tecnico: number; saldo_libre: number; compensaciones: number };
  vencimiento: string | null;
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
}

export interface FilaIibb extends TotalesIibb {
  codigo: number;
  nombre: string;
  nueva: boolean;
  variables: (Variable & { importe: number })[];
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
  /** Qué pasa. */
  detalle: string;
  /** Cómo se resuelve. */
  hacer: string;
}

export interface Resultado {
  /** De IIBB: el neto gravado, o el total si es monotributista. */
  base: number;
  ventas: TotalLibro;
  compras: TotalLibro;
  iibb: {
    filas: FilaIibb[];
    total: TotalesIibb;
    /** Lo que se reparte por coeficiente: la base menos las ventas de las jurisdicciones nuevas. */
    general: number;
    reparto_ok: boolean;
    /** Qué se le sumó o restó al impuesto, en palabras. */
    avisos_impuesto: string[];
    /** Solo si hay una jurisdicción nueva. */
    por_provincia: { nombre: string; importe: number }[];
  };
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
  /** Clases de archivo que faltan para cerrar el mes. */
  faltan: string[];
}

export interface ArchivoClase {
  clase: string;
  titulo: string;
  cargado: { nombre: string; cantidad: number; cargado: string } | null;
}

/** Una proyección hecha, para el historial. */
export interface ResumenProyeccion {
  id: string;
  cliente_id: string;
  cliente: string;
  cuit: string;
  periodo: string;
  /** Si ya se trajeron los datos de Xubio. */
  cargada: boolean;
  /** Hasta qué día tiene datos. */
  hasta: string;
  a_pagar: number;
  a_favor: number;
}

/** El IVA a pagar con lo registrado hasta un día del mes. Va aparte de la liquidación. */
export interface Proyeccion {
  id: string;
  cliente_id: string;
  cliente: string;
  cuit: string;
  periodo: string;
  saldo_tecnico: number;
  saldo_libre: number;
  /** Falta la clave de ARCA, de donde sale el saldo de IVA de la declaración presentada. */
  sin_arca: boolean;
  /** La declaración de IVA del mes anterior y lo que se le restó por deudas de otros meses. «disponible» es el saldo final: null si no se pudo mirar. */
  arca: { periodo: string; presentada: string; tecnico: number; libre: number; disponible: number | null; compensado: number;
    /** La compensación, en palabras. Vacía si no hubo. */
    explicacion: string[];
    /** Ya se presentó un mes posterior: Cuentas Tributarias no sirve para saber cómo estaba este saldo. */
    posterior: boolean } | null;
  iva: { debito: number; credito: number; a_pagar: number; tecnico_anterior: number; libre_anterior: number; retenciones: number; percepciones: number; compensaciones: number };
  a_favor: number;
  /** Lo que Xubio trajo sin decir de qué impuesto es: no se descontó. */
  sin_impuesto: { fecha: string; nombre: string; numero: string; concepto: string; importe: number }[];
  sin_impuesto_total: number;
  /** Lo demás para mirar de lo que trajo Xubio. */
  avisos: string[];
  /** La hoja que se le manda al cliente, como sale en el Excel. */
  hoja: HojaPapel;
  hasta: string;
  desde: string;
  fin: string;
  /** El último día que se puede elegir: hoy, o el cierre si el mes ya terminó. */
  tope: string;
  renglones: { nombre: string; importe: number }[];
  cantidad: { ventas: number; compras: number };
  /** De dónde salen las retenciones y percepciones; vacío si no se cargaron. */
  fuente: 'ARCA' | 'Xubio' | '';
  faltan: string[];
  cargado: string | null;
  /** Lo de Xubio se bajó antes del día elegido. */
  vieja: boolean;
  /** De dónde salen los saldos del mes anterior que se están usando. */
  saldo_de: 'mano' | 'arca' | 'liquidacion' | 'xubio' | '';
  /** Los saldos a favor del mes anterior que se conocen. */
  saldos: { origen: 'arca' | 'liquidacion' | 'xubio'; periodo: string; saldo_tecnico: number; saldo_libre: number; completo: boolean }[];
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
  /** Lo que dicen las declaraciones de IIBB en SIFERE, por jurisdicción: la del mes anterior y la de este mes si ya se presentó. */
  sifere?: { anterior: Record<string, number>; presentado: Record<string, number>; consultado: string };
  resultado: Resultado;
  /** Archivos de la última carga que no hacían falta. */
  omitidos: string[];
}

export interface SitioDescarga {
  clave: string;
  nombre: string;
  /** «parcial»: falló algo, pero lo que llegó a bajar quedó cargado. */
  estado: 'pendiente' | 'procesando' | 'ok' | 'parcial' | 'error' | 'cancelado';
  detalle: string;
  problemas: string[];
  captura: boolean;
  /** Cuándo empezó a bajar: lo cargado antes no vino de esta corrida. */
  desde: string;
}

/** Una celda del papel: v valor, e estilo, f formato, c y r columnas y filas que ocupa. */
export interface CeldaPapel {
  ref?: string;
  v?: string | number | null;
  e?: string;
  f?: 'importe' | 'dos' | 'coef' | 'pct' | 'cant' | 'fecha' | 'mes' | 'gral' | 'pesos' | 'alic' | 'pbase' | 'pcoef' | 'palic' | 'pcant' | 'pcont' | 'grande';
  /** Lados que llevan borde por estar en el marco de un recuadro: l, r, t, b. */
  b?: string;
  c?: number;
  r?: number;
  formula?: string;
  /** Una imagen que ocupa la celda (la pantalla de SIFERE en la hoja Sircreb) y su ancho en pantalla. */
  img?: string;
  iw?: number;
}

/** Lo que da distinto contra un FO 04-03 ya hecho. */
export interface Comparacion {
  archivo: string;
  causas: {
    titulo: string;
    pagina: number;
    excel: number;
    motivo: string;
    formato: 'importe' | 'coef';
    /** Es un dato cargado a mano: se puede copiar del Excel. */
    manual: boolean;
    solo_pagina: Movimiento[];
    solo_excel: Movimiento[];
  }[];
  resultados: { titulo: string; pagina: number; excel: number; igual: boolean }[];
  mismas_cuentas: boolean;
  cuentas_comprobadas: boolean;
  errores_excel: string[];
  manual: Pick<Manual, 'jurisdicciones' | 'transporte' | 'iva'> | null;
  /** La hoja «Liq» de los dos, celda por celda. */
  hojas: {
    pagina: HojaPapel;
    excel: HojaPapel;
    iguales: number;
    diferencias: { ref: string; titulo: string; pagina: string | number | null; excel: string | number | null; formato: CeldaPapel['f'] | '' }[];
  };
  /** Solo si se armó nada más que con los datos del Excel. */
  prueba?: { cliente: string; cuit: string; periodo: string; ventas: number; compras: number; movimientos: number; archivo_ok: boolean };
}
/** El asiento de provisión de IIBB de un mes. */
export interface ProvisionCliente {
  id: string; cliente: string; cuit: string;
  /** Si ya están las ventas del mes bajadas de Xubio. */
  listo: boolean; bajado: string; error: string; cantidad: number; base: number; iva: number; anticipo: number; avisos: string[];
  /** Lo más importante: vendió más de 15 millones donde no está dado de alta, o no se pudo revisar. */
  altas: string[];
  filas: { codigo: number; coeficiente: number; alicuota: number; ajuste_base: number; base: number; anticipo: number }[];
  /** Las cuentas del asiento: las de su empresa en Xubio, las elegidas y las recomendadas. */
  cuentas: CuentasAsiento;
  /** El asiento de provisión del mes que ya se creó en Xubio, si se sabe. */
  asiento: string;
}

export interface CuentaXubio { nombre: string; codigo: string }

export interface CuentasAsiento {
  lista: CuentaXubio[]; traidas: string; error: string;
  debe: CuentaXubio | null; haber: CuentaXubio | null;
  debe_recomendada: CuentaXubio | null; haber_recomendada: CuentaXubio | null;
}

export interface TraidoXubio {
  archivo: string; cuando: string;
  ventas: { fecha: string; tipo: string; numero: string; nombre: string; cuit: string; neto: number; iva: number; otros: number; total: number }[];
  totales: { neto: number; iva: number; otros: number; total: number };
  /** Lo que toma la provisión: la base es el neto de las tres alícuotas más lo exento, sin el IVA. */
  /** Monotributista: no discrimina IVA, su base es el total facturado. */
  mono: boolean;
  importes: { neto: Record<'21' | '10.5' | '27', number>; exento: number; base: number; iva: number; fuera: number };
  /** El archivo tal como lo bajó el bot, hoja por hoja. */
  hojas: { nombre: string; filas: string[][]; faltan: number }[];
}

export interface Provision {
  periodo: string;
  clientes: ProvisionCliente[];
  hoja: HojaPapel;
}

/** El bot que lleva los lotes a SIFERE Web. «sesion»: ya hay una abierta con ese CUIT y hay que preguntar. */
export interface BotSifere {
  activa: boolean;
  tarea: '' | 'probar' | 'importar';
  periodo: string;
  cliente: string;
  situacion: '' | 'ok' | 'error' | 'sesion';
  detalle: string;
  foto: boolean;
  registro: { hora: string; texto: string }[];
}

/** Lo que figura en el Padrón Web y no está cargado. */
export interface JurisdiccionHallada { codigo: number; nombre: string; alta: string }

/** El bot que busca jurisdicciones nuevas en el padrón. */
export interface BotPadron {
  activa: boolean;
  cliente: string;
  periodo: string;
  situacion: '' | 'ok' | 'error';
  detalle: string;
  paso: string;
  foto: boolean;
  cuando: string;
  nuevas: JurisdiccionHallada[];
  /** Con alta vieja: ya tienen coeficiente y lo carga la persona. */
  otras: JurisdiccionHallada[];
}

export interface PruebaXubio {
  activa: boolean;
  tarea: '' | 'bajar' | 'cuentas' | 'probar' | 'subir';
  periodo: string | null;
  clientes: { id: string; cliente: string; importe: number; estado: 'pendiente' | 'procesando' | 'ok' | 'ya' | 'error'; detalle: string; ya: string | null; foto: boolean }[];
  registro: { hora: string; texto: string }[];
}

export interface HojaPapel {
  nombre: string;
  anchos: number[];
  filas: CeldaPapel[][];
}

export interface VistaArchivo {
  titulo: string;
  nombre: string;
  avisos: string[];
  /** Las últimas `importes` columnas son números; `otro_mes` son posiciones de filas. */
  leido: { columnas: string[]; importes: number; filas: (string | number)[][]; totales: number[]; otro_mes: number[] };
  original: { nombre: string; filas: string[][]; faltan: number }[] | null;
}

export interface Descarga {
  activa: boolean;
  liquidacion: string | null;
  sitios: SitioDescarga[];
  registro: { hora: string; texto: string }[];
}

export const JURISDICCIONES: readonly (readonly [number, string])[] = [
  [901, 'CABA'], [902, 'Buenos Aires'], [903, 'Catamarca'], [904, 'Córdoba'], [905, 'Corrientes'], [906, 'Chaco'],
  [907, 'Chubut'], [908, 'Entre Ríos'], [909, 'Formosa'], [910, 'Jujuy'], [911, 'La Pampa'], [912, 'La Rioja'],
  [913, 'Mendoza'], [914, 'Misiones'], [915, 'Neuquén'], [916, 'Río Negro'], [917, 'Salta'], [918, 'San Juan'],
  [919, 'San Luis'], [920, 'Santa Cruz'], [921, 'Santa Fe'], [922, 'Santiago del Estero'], [923, 'Tierra del Fuego'],
  [924, 'Tucumán'],
];

export const nombreJurisdiccion = (codigo: number): string => JURISDICCIONES.find(([c]) => c === codigo)?.[1] ?? '';

/** Un cliente leído de un Excel o un texto, y qué pasaría al guardarlo. */
export interface ClienteLeido extends DatosCliente {
  id: string | null;
  renglon: string;
  estado: 'nuevo' | 'cambia' | 'igual' | 'error';
  error: string | null;
  cambios: string[];
  avisos: string[];
  claves: Sistema[];
}
export interface ClientesLeidos {
  clientes: ClienteLeido[];
  avisos: string[];
}
export type OrigenClientes = File | string;

export interface InfoActualizacion {
  actual: string;
  ultima: string | null;
  hay_nueva: boolean;
  notas: string;
  pagina: string | null;
  /** Solo la app instalada se actualiza sola. */
  puede_instalar: boolean;
}

export interface EstadoActualizacion {
  estado: 'inactivo' | 'bajando' | 'lista' | 'instalando' | 'error';
  porcentaje: number;
  mensaje: string;
}

/** Un renglón del lote de SIFERE: los campos y la línea del archivo. */
export interface RenglonLote {
  jurisdiccion: number; cuit: string; agente: string; fecha: string; sucursal: string; constancia: string;
  tipo: string; letra: string; original: string; importe: number; linea: string;
}

export interface DeduccionesCliente {
  id: string; cliente: string; cuit: string;
  /** La liquidación del mes, si está creada. */
  liquidacion: string;
  /** Los sitios que tocan por sus jurisdicciones: agip (901), arba (902). */
  sitios: string[];
  archivos: { clase: string; cantidad: number; cargado: string }[];
  faltan: string[];
  lotes: { percepciones: RenglonLote[]; retenciones: RenglonLote[] };
}

export interface Deducciones {
  periodo: string;
  clientes: DeduccionesCliente[];
}

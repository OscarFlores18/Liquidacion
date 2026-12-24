import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';
import { Cliente, Clientes, CuentasAsiento, BotPadron, BotSifere, Deducciones, ClientesLeidos, Comparacion, DatosCliente, Descarga, EstadoActualizacion, HojaPapel, InfoActualizacion, Liquidacion, Manual, OrigenClientes, Provision, Proyeccion, PruebaXubio, TraidoXubio, Resumen, ResumenProyeccion, Sistema, VistaArchivo } from './modelos';

@Injectable({ providedIn: 'root' })
export class Api {
  private readonly http = inject(HttpClient);

  liquidaciones = () => this.pedir(this.http.get<Resumen[]>('/api/liquidaciones'));
  deducciones = (periodo?: string) => this.pedir(this.http.get<Deducciones>('/api/deducciones', { params: periodo ? { periodo } : {} }));
  loteSifere = (periodo: string, cliente: string, lote: string) =>
    this.pedir(this.http.get(`/api/deducciones/${periodo}/${cliente}/${lote}`, { responseType: 'blob' }));
  traerDeducciones = (periodo: string, cliente: string) => this.pedir(this.http.post<Descarga>(`/api/deducciones/${periodo}/${cliente}/traer`, {}));
  llevarASifere = (tarea: 'probar' | 'importar', periodo: string, cliente: string, cortar: boolean) =>
    this.pedir(this.http.post<BotSifere>(`/api/deducciones/${periodo}/${cliente}/sifere/${tarea}`, { cortar }));
  botSifere = () => this.pedir(this.http.get<BotSifere>('/api/deducciones-sifere'));
  cancelarSifere = () => this.pedir(this.http.post<BotSifere>('/api/deducciones-sifere/cancelar', {}));
  provision = (periodo?: string, ids?: string[]) =>
    this.pedir(this.http.get<Provision>('/api/provision', { params: { ...(periodo ? { periodo } : {}), ...(ids ? { ids: ids.join(',') } : {}) } }));
  provisionExcel = (periodo: string, ids: string[]) =>
    this.pedir(this.http.get(`/api/provision/${periodo}/excel`, { params: { ids: ids.join(',') }, responseType: 'blob' }));
  provisionTraido = (periodo: string, cliente: string) => this.pedir(this.http.get<TraidoXubio>(`/api/provision/${periodo}/ventas/${cliente}`));
  provisionCuentas = (cliente: string, debe: string, haber: string) =>
    this.pedir(this.http.put<CuentasAsiento>(`/api/provision/cuentas/${cliente}`, { debe, haber }));
  provisionXubio = (tarea: 'bajar' | 'cuentas' | 'probar' | 'subir', periodo: string, ids: string[]) =>
    this.pedir(this.http.post<PruebaXubio>(`/api/provision/${periodo}/xubio/${tarea}`, { ids }));
  pruebaXubio = () => this.pedir(this.http.get<PruebaXubio>('/api/provision-xubio'));
  cancelarPruebaXubio = () => this.pedir(this.http.post<PruebaXubio>('/api/provision-xubio/cancelar', {}));
  liquidacion = (id: string) => this.pedir(this.http.get<Liquidacion>(`/api/liquidaciones/${id}`));
  crear = (cliente_id: string, periodo: string) =>
    this.pedir(this.http.post<Liquidacion>('/api/liquidaciones', { cliente_id, periodo }));
  importarPapel = (archivo: File) =>
    this.pedir(this.http.post<Liquidacion>('/api/liquidaciones/importar', formulario('archivo', [archivo])));
  borrar = (id: string) => this.pedir(this.http.delete<void>(`/api/liquidaciones/${id}`));
  guardar = (id: string, manual: Manual) =>
    this.pedir(this.http.put<Liquidacion>(`/api/liquidaciones/${id}/manual`, manual));
  /** De nuevo con los datos de la ficha del cliente; los archivos quedan. */
  rearmar = (id: string) => this.pedir(this.http.post<Liquidacion>(`/api/liquidaciones/${id}/rearmar`, {}));
  proyecciones = () => this.pedir(this.http.get<ResumenProyeccion[]>('/api/proyecciones'));
  /** La de ese cliente y ese mes; si no hay, la empieza. */
  abrirProyeccion = (cliente_id: string, periodo: string) => this.pedir(this.http.post<Proyeccion>('/api/proyecciones', { cliente_id, periodo }));
  proyeccion = (id: string) => this.pedir(this.http.get<Proyeccion>(`/api/proyecciones/${id}`));
  cambiarProyeccion = (id: string, datos: Partial<Pick<Proyeccion, 'hasta' | 'saldo_tecnico' | 'saldo_libre'>>) =>
    this.pedir(this.http.put<Proyeccion>(`/api/proyecciones/${id}`, datos));
  traerProyeccion = (id: string) => this.pedir(this.http.post<Descarga>(`/api/proyecciones/${id}/traer`, {}));
  proyeccionExcel = (id: string) => this.pedir(this.http.get(`/api/proyecciones/${id}/excel`, { responseType: 'blob' }));
  borrarProyeccion = (id: string) => this.pedir(this.http.delete<void>(`/api/proyecciones/${id}`));
  cargar = (id: string, archivos: File[]) =>
    this.pedir(this.http.post<Liquidacion>(`/api/liquidaciones/${id}/archivos`, formulario('archivos', archivos)));
  quitar = (id: string, clase: string) =>
    this.pedir(this.http.delete<Liquidacion>(`/api/liquidaciones/${id}/archivos/${clase}`));
  sinMovimientos = (id: string, clase: string) =>
    this.pedir(this.http.put<Liquidacion>(`/api/liquidaciones/${id}/archivos/${clase}/vacio`, {}));
  vista = (id: string, clase: string) => this.pedir(this.http.get<VistaArchivo>(`/api/liquidaciones/${id}/archivos/${clase}/vista`));
  original = (id: string, clase: string) =>
    this.pedir(this.http.get(`/api/liquidaciones/${id}/archivos/${clase}/original`, { responseType: 'blob' }));
  /** La hoja «Liq» del FO 04-03, con las fórmulas resueltas. */
  hojaLiq = (id: string) => this.pedir(this.http.get<HojaPapel[]>(`/api/liquidaciones/${id}/liq`));
  comparar = (id: string, archivo: File) =>
    this.pedir(this.http.post<Comparacion>(`/api/liquidaciones/${id}/comparar`, formulario('archivo', [archivo])));
  /** Arma la «Liq» solo con los datos de un FO 04-03, sin guardar nada. */
  probar = (archivo: File) => this.pedir(this.http.post<Comparacion>('/api/prueba', formulario('archivo', [archivo])));
  probarExcel = (archivo: File) => this.pedir(this.http.post('/api/prueba/excel', formulario('archivo', [archivo]), { responseType: 'blob' }));
  borrador = (id: string) => this.pedir(this.http.get<HojaPapel[]>(`/api/liquidaciones/${id}/borrador`));
  borradorExcel = (id: string) => this.pedir(this.http.get(`/api/liquidaciones/${id}/borrador/excel`, { responseType: 'blob' }));
  excel = (id: string) => this.pedir(this.http.get(`/api/liquidaciones/${id}/excel`, { responseType: 'blob' }));

  descargar = (id: string, sitios: string[]) =>
    this.pedir(this.http.post<Descarga>(`/api/liquidaciones/${id}/descargar`, { sitios }));
  descarga = () => this.pedir(this.http.get<Descarga>('/api/descarga'));
  captura = (sitio: string) => this.pedir(this.http.get(`/api/descarga/captura/${sitio}`, { responseType: 'blob' }));
  buscarJurisdicciones = (cliente_id: string, periodo?: string) => this.pedir(this.http.post<BotPadron>('/api/padron', { cliente_id, periodo }));
  padron = () => this.pedir(this.http.get<BotPadron>('/api/padron'));
  cancelarPadron = () => this.pedir(this.http.post<BotPadron>('/api/padron/cancelar', {}));
  fotoPadron = () => this.pedir(this.http.get('/api/padron/foto', { responseType: 'blob' }));
  aplicarPadron = (id: string) => this.pedir(this.http.post<Liquidacion>(`/api/liquidaciones/${id}/padron`, {}));
  cancelarDescarga = () => this.pedir(this.http.post<Descarga>('/api/descarga/cancelar', {}));

  clientes = () => this.pedir(this.http.get<Clientes>('/api/clientes'));
  guardarCliente = (datos: DatosCliente, id?: string) =>
    this.pedir(id ? this.http.put<Cliente>(`/api/clientes/${id}`, datos) : this.http.post<Cliente>('/api/clientes', datos));
  borrarCliente = (id: string) => this.pedir(this.http.delete<void>(`/api/clientes/${id}`));
  guardarClave = (id: string, sistema: Sistema, usuario: string, clave: string) =>
    this.pedir(this.http.put<void>(`/api/clientes/${id}/claves/${sistema}`, { usuario, clave }));
  guardarXubio = (usuario: string, clave: string) => this.pedir(this.http.put<void>('/api/xubio', { usuario, clave }));
  /** Sin `guardar`, solo dice qué leyó y qué cambiaría. */
  importarClientes = (origen: OrigenClientes, guardar: boolean) => {
    const datos = typeof origen === 'string' ? new FormData() : formulario('archivo', [origen]);
    if (typeof origen === 'string') datos.append('texto', origen);
    datos.append('guardar', String(guardar));
    return this.pedir(this.http.post<ClientesLeidos>('/api/clientes/importar', datos));
  };
  /** En la app instalada, además, empieza a bajar la versión nueva. */
  actualizacion = () => this.pedir(this.http.get<InfoActualizacion>('/api/actualizacion'));
  estadoActualizacion = () => this.pedir(this.http.get<EstadoActualizacion>('/api/actualizacion/estado'));
  bajarActualizacion = () => this.pedir(this.http.post<EstadoActualizacion>('/api/actualizacion/bajar', {}));
  instalarActualizacion = () => this.pedir(this.http.post<EstadoActualizacion>('/api/actualizacion/instalar', {}));
  modeloClientes = () => this.pedir(this.http.get('/api/clientes/modelo', { responseType: 'blob' }));

  /** Los errores salen como Error con un texto para mostrar. */
  private async pedir<T>(pedido: Observable<T>): Promise<T> {
    try {
      return await firstValueFrom(pedido, { defaultValue: undefined as T });
    } catch (e) {
      const r = e as HttpErrorResponse;
      const detalle: unknown = r.error?.detail;
      if (typeof detalle === 'string') throw new Error(detalle);
      throw new Error(
        r.status === 0 || r.status >= 500
          ? 'No se pudo hablar con el programa. Fijate que el backend esté prendido.'
          : 'No se pudo completar el pedido.',
      );
    }
  }
}

function formulario(campo: string, archivos: File[]): FormData {
  const datos = new FormData();
  for (const a of archivos) datos.append(campo, a, a.name);
  return datos;
}

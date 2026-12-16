import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';
import { Cliente, Clientes, DatosCliente, Descarga, Liquidacion, Manual, Resumen, Sistema } from './modelos';

@Injectable({ providedIn: 'root' })
export class Api {
  private readonly http = inject(HttpClient);

  liquidaciones = () => this.pedir(this.http.get<Resumen[]>('/api/liquidaciones'));
  liquidacion = (id: string) => this.pedir(this.http.get<Liquidacion>(`/api/liquidaciones/${id}`));
  crear = (cliente_id: string, periodo: string) =>
    this.pedir(this.http.post<Liquidacion>('/api/liquidaciones', { cliente_id, periodo }));
  importarPapel = (archivo: File) =>
    this.pedir(this.http.post<Liquidacion>('/api/liquidaciones/importar', formulario('archivo', [archivo])));
  borrar = (id: string) => this.pedir(this.http.delete<void>(`/api/liquidaciones/${id}`));
  guardar = (id: string, manual: Manual) =>
    this.pedir(this.http.put<Liquidacion>(`/api/liquidaciones/${id}/manual`, manual));
  cargar = (id: string, archivos: File[]) =>
    this.pedir(this.http.post<Liquidacion>(`/api/liquidaciones/${id}/archivos`, formulario('archivos', archivos)));
  quitar = (id: string, clase: string) =>
    this.pedir(this.http.delete<Liquidacion>(`/api/liquidaciones/${id}/archivos/${clase}`));
  sinMovimientos = (id: string, clase: string) =>
    this.pedir(this.http.put<Liquidacion>(`/api/liquidaciones/${id}/archivos/${clase}/vacio`, {}));
  excel = (id: string) => this.pedir(this.http.get(`/api/liquidaciones/${id}/excel`, { responseType: 'blob' }));

  descargar = (id: string, sitios: string[]) =>
    this.pedir(this.http.post<Descarga>(`/api/liquidaciones/${id}/descargar`, { sitios }));
  descarga = () => this.pedir(this.http.get<Descarga>('/api/descarga'));
  cancelarDescarga = () => this.pedir(this.http.post<Descarga>('/api/descarga/cancelar', {}));

  clientes = () => this.pedir(this.http.get<Clientes>('/api/clientes'));
  guardarCliente = (datos: DatosCliente, id?: string) =>
    this.pedir(id ? this.http.put<Cliente>(`/api/clientes/${id}`, datos) : this.http.post<Cliente>('/api/clientes', datos));
  borrarCliente = (id: string) => this.pedir(this.http.delete<void>(`/api/clientes/${id}`));
  guardarClave = (id: string, sistema: Sistema, usuario: string, clave: string) =>
    this.pedir(this.http.put<void>(`/api/clientes/${id}/claves/${sistema}`, { usuario, clave }));
  guardarXubio = (usuario: string, clave: string) => this.pedir(this.http.put<void>('/api/xubio', { usuario, clave }));
  importarClientes = (archivo: File) =>
    this.pedir(
      this.http.post<{ nuevos: number; total: number; omitidos: string[] }>('/api/clientes/importar', formulario('archivo', [archivo])),
    );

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

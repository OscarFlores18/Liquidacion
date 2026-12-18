import { Component, computed, inject, input, output, signal } from '@angular/core';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe, PeriodoPipe } from './core/formato';
import { Comparacion, Liquidacion, Manual } from './core/modelos';
import { Avisos, Zona, guardarComo } from './core/ui';
import { DosHojas } from './dos-hojas';

/** Contra un FO 04-03 ya hecho, recuadro por recuadro: qué da distinto y por qué. Comparar no cambia nada. */
@Component({
  selector: 'app-comparador',
  imports: [CuitPipe, DosHojas, FechaPipe, ImportePipe, PeriodoPipe, Zona],
  template: `
    <section class="mf-panel">
      <div class="mf-panel-titulo">
        @if (liq()) {
          <h2>Comparar con tu Excel</h2>
          <div class="ps-partes" role="group" aria-label="Con qué se arma la hoja de la página">
            <button type="button" [attr.aria-pressed]="!solo()" [disabled]="ocupada()" (click)="elegir(false)">Con lo cargado en la página</button>
            <button type="button" [attr.aria-pressed]="solo()" [disabled]="ocupada()" (click)="elegir(true)">Solo con los datos del Excel</button>
          </div>
        } @else {
          <h2>Probar: armar la Liq solo con un Excel</h2>
          <span class="mf-sub">Toma sus ventas, compras y percepciones, arma la hoja desde cero y la pone al lado de la tuya. No guarda nada</span>
        }
        <div class="mf-filtros">
          @if (c()) {
            @if (c()!.prueba) { <button type="button" class="mf-btn mf-btn-chico" [disabled]="ocupada()" (click)="bajar()">Descargar el Excel armado</button> }
            <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" [disabled]="ocupada()" (click)="cerrar()">Usar otro Excel</button>
          }
          @if (liq()) { <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="volver.emit()">← Volver a la hoja</button> }
        </div>
      </div>
      @if (falla()) { <div class="mf-aviso mf-aviso-error cp-sep" role="alert">{{ falla() }}</div> }
      @if (c(); as c) {
        @if (c.prueba; as p) {
          <div class="mf-aviso cp-estado" role="status" [class.mf-aviso-ok]="p.archivo_ok" [class.mf-aviso-error]="!p.archivo_ok">
            <strong>{{ p.archivo_ok ? '✓ El archivo se armó bien' : 'El archivo armado no da lo mismo al volver a leerlo' }}</strong>
            <span>{{ p.cliente }} · {{ p.periodo | periodo }} · {{ p.ventas }} ventas, {{ p.compras }} compras y {{ p.movimientos }} retenciones y percepciones, todo de «{{ c.archivo }}»</span>
          </div>
        } @else {
          <div class="mf-aviso cp-estado" role="status" [class.mf-aviso-ok]="iguales()" [class.mf-aviso-alerta]="!iguales()">
            @if (iguales()) {
              <strong>Los resultados dan lo mismo que tu Excel, al centavo.</strong>
            } @else if (c.mismas_cuentas && c.cuentas_comprobadas) {
              <strong>Las cuentas son las mismas; lo que cambia son los datos.</strong> <span>Abajo está qué dato es distinto y por qué.</span>
            } @else if (c.causas.length) {
              <strong>Hay diferencias entre la página y tu Excel.</strong>
            } @else {
              <strong>Los datos son los mismos, pero alguna celda de tu Excel no da la cuenta.</strong>
            }
          </div>
        }
        <app-dos-hojas [hojas]="c.hojas" [archivo]="c.archivo" [izquierda]="c.prueba ? 'Armada por la página' : 'La página'" />

        @for (x of c.causas; track x.titulo) {
          <article class="cp-causa">
            <header>
              <h3>{{ x.titulo }}</h3>
              <dl class="cp-montos">
                <div><dt>Página</dt><dd>{{ x.pagina | importe: (x.formato === 'coef' ? 6 : 2) }}</dd></div>
                <div><dt>Tu Excel</dt><dd>{{ x.excel | importe: (x.formato === 'coef' ? 6 : 2) }}</dd></div>
                <div class="cp-dif"><dt>Diferencia</dt><dd>{{ x.pagina - x.excel | importe: (x.formato === 'coef' ? 6 : 2) }}</dd></div>
              </dl>
            </header>
            <p>{{ x.motivo }}</p>
            @if (x.solo_pagina.length || x.solo_excel.length) {
              <details>
                <summary>Ver cuáles son ({{ x.solo_pagina.length + x.solo_excel.length }})</summary>
                <div class="mf-scroll">
                  <table class="mf-tabla">
                    <thead><tr><th>Está solo en</th><th>Fecha</th><th>Nombre</th><th>CUIT</th><th>Comprobante</th><th class="num">Importe</th></tr></thead>
                    <tbody>
                      @for (m of x.solo_pagina; track $index) {
                        <tr><td><span class="mf-badge mf-badge-acento">La página</span></td><td>{{ m.fecha | fecha }}</td><td>{{ m.nombre }}</td><td>{{ m.cuit | cuit }}</td><td>{{ m.numero }}</td><td class="num">{{ m.importe | importe }}</td></tr>
                      }
                      @for (m of x.solo_excel; track $index) {
                        <tr><td><span class="mf-badge mf-badge-aviso">Tu Excel</span></td><td>{{ m.fecha | fecha }}</td><td>{{ m.nombre }}</td><td>{{ m.cuit | cuit }}</td><td>{{ m.numero }}</td><td class="num">{{ m.importe | importe }}</td></tr>
                      }
                    </tbody>
                  </table>
                </div>
              </details>
            }
          </article>
        }

        @if (c.errores_excel.length) {
          <div class="mf-aviso mf-aviso-error cp-sep">
            <strong>Errores que tiene tu Excel</strong>
            <ul>@for (e of c.errores_excel; track $index) { <li>{{ e }}</li> }</ul>
          </div>
        }

        @if (c.causas.length) {
          <div class="cp-acciones">
            @if (hayManual()) {
              <button type="button" class="mf-btn" [disabled]="ocupada()" (click)="usarManual()">Copiar solo los saldos y ajustes de mi Excel</button>
            }
            <button type="button" class="mf-btn mf-btn-suave" [disabled]="ocupada()" (click)="usarTodo()">Dejarla igual a mi Excel</button>
            <span class="mf-ayuda">«Igual a mi Excel» reemplaza los archivos cargados por los datos de tu planilla, también donde le faltan percepciones.</span>
          </div>
        }
      } @else {
        <app-zona titulo="Soltá tu FO 04-03" ayuda="El Excel con la hoja «Liq» y las de ventas, compras y percepciones" tipos=".xlsx" [ocupada]="ocupada()" (archivos)="comparar($event[0])" />
      }
    </section>
  `,
})
export class Comparador {
  /** Sin liquidación solo se puede armar con los datos del Excel. */
  readonly liq = input<Liquidacion | null>(null);
  readonly volver = output<void>();
  readonly manual = output<Partial<Manual>>();
  readonly reemplazada = output<Liquidacion>();

  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  protected readonly c = signal<Comparacion | null>(null);
  protected readonly falla = signal('');
  protected readonly ocupada = signal(false);
  private readonly pedida = signal(false);
  protected readonly solo = computed(() => this.pedida() || !this.liq());
  private archivo?: File;

  protected iguales(): boolean {
    return this.c()!.mismas_cuentas && this.c()!.resultados.every((x) => x.igual);
  }

  protected hayManual(): boolean {
    return this.c()!.causas.some((x) => x.manual);
  }

  protected cerrar(): void {
    this.archivo = undefined;
    this.c.set(null);
    this.falla.set('');
  }

  protected elegir(solo: boolean): void {
    if (solo === this.pedida()) return;
    this.pedida.set(solo);
    this.c.set(null);
    if (this.archivo) void this.comparar(this.archivo);
  }

  protected async bajar(): Promise<void> {
    this.ocupada.set(true);
    try {
      const p = this.c()!.prueba!;
      guardarComo(await this.api.probarExcel(this.archivo!), `Prueba FO 04-03 ${p.cliente} ${p.periodo.slice(5)}-${p.periodo.slice(0, 4)}.xlsx`);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.ocupada.set(false);
    }
  }

  protected async comparar(archivo: File): Promise<void> {
    this.archivo = archivo;
    this.ocupada.set(true);
    this.falla.set('');
    try {
      this.c.set(await (this.solo() ? this.api.probar(archivo) : this.api.comparar(this.liq()!.id, archivo)));
    } catch (e) {
      this.c.set(null);
      this.falla.set((e as Error).message);
    } finally {
      this.ocupada.set(false);
    }
  }

  protected usarManual(): void {
    const { jurisdicciones, transporte, iva } = this.c()!.manual!;
    this.manual.emit({ jurisdicciones, transporte, iva });
    this.cerrar();
    this.avisos.listo('Se copiaron los saldos, coeficientes y ajustes de tu Excel');
  }

  protected async usarTodo(): Promise<void> {
    const si = await this.avisos.confirmar('¿Dejarla igual a tu Excel?',
      'Se reemplazan las ventas, compras, percepciones y saldos cargados por los de tu planilla. Para volver a lo que informan los organismos hay que cargar de nuevo sus archivos.', 'Reemplazar');
    if (!si) return;
    this.ocupada.set(true);
    try {
      this.reemplazada.emit(await this.api.cargar(this.liq()!.id, [this.archivo!]));
      await this.comparar(this.archivo!);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.ocupada.set(false);
    }
  }
}

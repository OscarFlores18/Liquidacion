import { Component, inject, signal } from '@angular/core';
import { Api } from './core/api';
import { CuitPipe, PeriodoPipe } from './core/formato';
import { Comparacion } from './core/modelos';
import { Avisos, guardarComo } from './core/ui';
import { DosHojas } from './dos-hojas';

interface Prueba {
  archivo: File;
  /** Lo que devolvió la página, o por qué no se pudo. */
  resultado?: Comparacion;
  falla?: string;
  bajado?: boolean;
}

interface Reciente {
  cliente: string;
  periodo: string;
  distintos: number;
  bien: boolean;
  fecha: string;
}

const CLAVE = 'lq-pruebas';

function recientes(): Reciente[] {
  try {
    const datos = JSON.parse(localStorage.getItem(CLAVE) ?? '[]');
    return Array.isArray(datos) ? datos : [];
  } catch {
    return [];
  }
}

/** Armar el FO 04-03 solo con un Excel, para ver que el archivo sale bien. No guarda ninguna liquidación. */
@Component({
  selector: 'app-probar',
  imports: [CuitPipe, DosHojas, PeriodoPipe],
  host: { class: 'fx' },
  template: `
    <div>
      <h2 class="fx-titulo">Probar un Excel</h2>
      <p class="mf-sub">Arma el FO 04-03 desde cero, solo con los datos de tu planilla, y lo pone al lado del tuyo. No cambia ninguna liquidación.</p>
    </div>

    <div class="fx-grilla">
      <section class="mf-panel" aria-labelledby="t-elegir">
        <div>
          <h2 id="t-elegir"><span class="mf-paso-num" aria-hidden="true">1</span>Elegí los archivos</h2>
          <p class="mf-sub">Los FO 04-03 ya hechos, con las hojas «Liq», Ventas y Compras. Pueden ser de varios clientes o meses.</p>
        </div>
        <div class="fx-cuerpo">
          <div class="fx-zona" [class.fx-con-archivos]="pruebas().length" [class.fx-encima]="encima()"
            (dragover)="$event.preventDefault(); encima.set(!leyendo())" (dragleave)="encima.set(false)" (drop)="soltar($event)">
            @if (pruebas().length) {
              <ul class="fx-elegidos">
                @for (p of pruebas(); track p.archivo) {
                  <li>
                    <span class="mf-badge" [class.mf-badge-ok]="p.resultado" [class.mf-badge-error]="p.falla">{{ p.falla ? 'Falló' : p.resultado ? 'Armado' : 'Excel' }}</span>
                    <span class="fx-nombre">
                      <strong>{{ p.resultado?.prueba?.cliente || p.archivo.name }}</strong>
                      @if (p.resultado) { <small>{{ p.archivo.name }}</small> }
                    </span>
                    <button type="button" class="mf-icono-btn" [disabled]="leyendo()" (click)="quitar(p)" [attr.aria-label]="'Quitar ' + p.archivo.name" title="Quitar">✕</button>
                  </li>
                }
              </ul>
              <div class="fx-agregar">
                <span><span class="mf-tenue">Arrastrá más acá o</span>
                  <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" [disabled]="leyendo()" (click)="campo.click()">Agregar</button></span>
                <span>
                  <button type="button" class="mf-btn mf-btn-suave" [disabled]="leyendo()" (click)="limpiar()">Sacar todos</button>
                  <button type="button" class="mf-btn" [disabled]="leyendo() || !pendientes()" [attr.aria-busy]="leyendo()" (click)="armar()">
                    {{ leyendo() ? 'Armando…' : pendientes() ? 'Armar el Excel (' + pendientes() + ')' : 'Ya están armados' }}</button>
                </span>
              </div>
            } @else {
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 15V4M7 9l5-5 5 5M5 15v3a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-3" /></svg>
              <strong class="fx-zona-titulo">Arrastrá los archivos acá</strong>
              <span class="mf-sub">o elegilos desde la computadora</span>
              <button type="button" class="mf-btn mf-btn-suave" (click)="campo.click()">Elegir archivos</button>
              <small class="mf-tenue">Excel del FO 04-03 (.xlsx)</small>
            }
            <input #campo type="file" hidden multiple accept=".xlsx" (change)="elegir(campo)" />
          </div>
          @if (rechazo()) { <div class="mf-aviso mf-aviso-error cp-sep" role="alert">{{ rechazo() }}</div> }
        </div>
      </section>

      <section class="mf-panel" aria-labelledby="t-armado">
        <div>
          <h2 id="t-armado"><span class="mf-paso-num" aria-hidden="true">2</span>Revisá y descargá</h2>
          <p class="mf-sub">Mirá qué se leyó, compará con tu planilla y bajate el Excel que arma la página.</p>
        </div>
        <div class="fx-cuerpo" aria-live="polite">
          @if (hechas().length) {
            @for (p of hechas(); track p.archivo) {
              <article class="fx-resultado">
                @if (p.resultado; as c) {
                  @let d = c.prueba!;
                  <h3 class="fx-cliente">{{ d.cliente }} <span class="mf-tenue">· {{ d.periodo | periodo }} · CUIT {{ d.cuit | cuit }}</span></h3>
                  <ol class="fx-pasos">
                    <li>
                      <span class="fx-num" aria-hidden="true">1</span>
                      <div>
                        <h4>Revisá lo que se leyó</h4>
                        <dl class="fx-leido">
                          <div><dt>Ventas</dt><dd>{{ d.ventas }}</dd></div>
                          <div><dt>Compras</dt><dd>{{ d.compras }}</dd></div>
                          <div><dt>Ret. y percepciones</dt><dd>{{ d.movimientos }}</dd></div>
                        </dl>
                        @if (c.errores_excel.length) {
                          <details class="fx-errores">
                            <summary>{{ c.errores_excel.length }} {{ c.errores_excel.length === 1 ? 'cosa para mirar' : 'cosas para mirar' }} en tu Excel</summary>
                            <ul>@for (e of c.errores_excel; track $index) { <li>{{ e }}</li> }</ul>
                          </details>
                        }
                      </div>
                    </li>
                    <li>
                      <span class="fx-num" aria-hidden="true">2</span>
                      <div>
                        <h4>Compará con tu planilla</h4>
                        <p class="fx-linea">
                          @if (c.hojas.diferencias.length; as n) {
                            <span class="mf-badge mf-badge-aviso">{{ n }} {{ n === 1 ? 'recuadro distinto' : 'recuadros distintos' }}</span>
                          } @else { <span class="mf-badge mf-badge-ok">✓ Los {{ c.hojas.iguales }} recuadros son iguales</span> }
                          <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" [attr.aria-pressed]="viendo() === p" (click)="ver(p)">{{ viendo() === p ? 'Cerrar las hojas' : 'Ver las dos hojas' }}</button>
                        </p>
                      </div>
                    </li>
                    <li>
                      <span class="fx-num" aria-hidden="true">3</span>
                      <div>
                        <h4>Descargá el Excel armado</h4>
                        @if (!d.archivo_ok) { <p class="mf-aviso mf-aviso-error">El archivo armado no da lo mismo al volver a leerlo: revisalo antes de usarlo.</p> }
                        <p class="fx-linea">
                          <button type="button" class="mf-btn" [disabled]="!!bajando()" [attr.aria-busy]="bajando() === p" (click)="bajar(p)">{{ bajando() === p ? 'Preparando…' : '⬇ Descargar FO 04-03' }}</button>
                          @if (p.bajado) { <span class="fx-hecho">✓ Descargado</span> }
                          @else if (d.archivo_ok) { <span class="mf-tenue">Comprobado: al volver a leerlo da lo mismo</span> }
                        </p>
                      </div>
                    </li>
                  </ol>
                } @else {
                  <div class="mf-aviso mf-aviso-error" role="alert">{{ p.falla }}</div>
                }
              </article>
            }
          } @else {
            <div class="fx-vacio">
              <strong>{{ leyendo() ? 'Armando el Excel…' : 'Acá aparece el Excel armado' }}</strong>
              @if (!leyendo()) {
                <span>Elegí los archivos en el paso 1 y tocá «Armar el Excel».</span>
                @if (ultimas().length) {
                  <div class="fx-ultimas">
                    <h3>Últimas pruebas</h3>
                    <ul>
                      @for (u of ultimas(); track u.fecha) {
                        <li><span class="fx-nombre"><strong>{{ u.cliente }}</strong><small>{{ u.periodo | periodo }} · {{ cuando(u.fecha) }}</small></span>
                          <span class="mf-badge" [class]="u.bien && !u.distintos ? 'mf-badge-ok' : 'mf-badge-aviso'">{{ !u.bien ? 'Para revisar' : u.distintos ? u.distintos + (u.distintos === 1 ? ' distinto' : ' distintos') : 'Igual' }}</span></li>
                      }
                    </ul>
                  </div>
                }
              }
            </div>
          }
        </div>
      </section>
    </div>

    @if (viendo(); as p) {
      <section class="mf-panel" id="hojas" aria-label="Las dos hojas">
        <div class="mf-panel-titulo">
          <h2>{{ p.resultado!.prueba!.cliente }}</h2><span class="mf-sub">{{ p.resultado!.prueba!.periodo | periodo }}</span>
          <div class="mf-filtros"><button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="viendo.set(null)">Cerrar</button></div>
        </div>
        @for (unica of [p]; track unica.archivo) {
          <app-dos-hojas [hojas]="unica.resultado!.hojas" [archivo]="unica.archivo.name" izquierda="Armada por la página" />
        }
      </section>
    }
  `,
})
export class Probar {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);

  protected readonly pruebas = signal<Prueba[]>([]);
  protected readonly encima = signal(false);
  protected readonly leyendo = signal(false);
  protected readonly rechazo = signal('');
  protected readonly bajando = signal<Prueba | null>(null);
  protected readonly viendo = signal<Prueba | null>(null);
  protected readonly ultimas = signal(recientes());

  protected pendientes(): number {
    return this.pruebas().filter((p) => !p.resultado && !p.falla).length;
  }

  protected hechas(): Prueba[] {
    return this.pruebas().filter((p) => p.resultado || p.falla);
  }

  protected soltar(e: DragEvent): void {
    e.preventDefault();
    this.encima.set(false);
    this.sumar([...(e.dataTransfer?.files ?? [])]);
  }

  protected elegir(campo: HTMLInputElement): void {
    this.sumar([...(campo.files ?? [])]);
    campo.value = '';
  }

  private sumar(archivos: File[]): void {
    if (this.leyendo() || !archivos.length) return;
    const validos = archivos.filter((a) => /\.xlsx$/i.test(a.name));
    this.rechazo.set(validos.length < archivos.length ? 'Solo se aceptan Excel .xlsx con el FO 04-03.' : '');
    // El mismo archivo otra vez (por ejemplo, corregido) reemplaza al que estaba.
    const nuevos = new Set(validos.map((a) => a.name));
    if (nuevos.has(this.viendo()?.archivo.name ?? '')) this.viendo.set(null);
    this.pruebas.update((l) => [...l.filter((p) => !nuevos.has(p.archivo.name)), ...validos.map((archivo) => ({ archivo }))]);
  }

  protected quitar(p: Prueba): void {
    if (this.viendo() === p) this.viendo.set(null);
    this.pruebas.update((l) => l.filter((x) => x !== p));
  }

  protected limpiar(): void {
    this.pruebas.set([]);
    this.viendo.set(null);
    this.rechazo.set('');
  }

  protected async armar(): Promise<void> {
    this.leyendo.set(true);
    for (const p of this.pruebas().filter((x) => !x.resultado && !x.falla)) {
      try {
        const resultado = await this.api.probar(p.archivo);
        this.cambiar(p, { resultado });
        this.anotar(resultado);
      } catch (e) {
        const texto = (e as Error).message;
        this.cambiar(p, { falla: texto.startsWith(p.archivo.name) ? texto : `${p.archivo.name}: ${texto}` });
      }
    }
    this.leyendo.set(false);
  }

  protected ver(p: Prueba): void {
    this.viendo.set(this.viendo() === p ? null : p);
    if (this.viendo()) setTimeout(() => document.getElementById('hojas')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }

  protected async bajar(p: Prueba): Promise<void> {
    this.bajando.set(p);
    try {
      const { cliente, periodo } = p.resultado!.prueba!;
      guardarComo(await this.api.probarExcel(p.archivo), `Prueba FO 04-03 ${cliente} ${periodo.slice(5)}-${periodo.slice(0, 4)}.xlsx`);
      this.cambiar(p, { bajado: true });
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.bajando.set(null);
    }
  }

  protected cuando(iso: string): string {
    return new Date(iso).toLocaleString('es-AR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  }

  private cambiar(p: Prueba, parte: Partial<Prueba>): void {
    const nueva = { ...p, ...parte };
    this.pruebas.update((l) => l.map((x) => (x === p ? nueva : x)));
    if (this.viendo() === p) this.viendo.set(nueva);
  }

  private anotar(c: Comparacion): void {
    const { cliente, periodo, archivo_ok } = c.prueba!;
    const nueva = { cliente, periodo, distintos: c.hojas.diferencias.length, bien: archivo_ok, fecha: new Date().toISOString() };
    this.ultimas.update((l) => [nueva, ...l].slice(0, 5));
    try {
      localStorage.setItem(CLAVE, JSON.stringify(this.ultimas()));
    } catch {
      /* sin almacenamiento: dura hasta cerrar la ventana */
    }
  }
}

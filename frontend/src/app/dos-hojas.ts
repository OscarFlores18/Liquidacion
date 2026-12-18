import { Component, ElementRef, afterNextRender, computed, inject, input, signal } from '@angular/core';
import { escribirNumero } from './core/formato';
import { Comparacion } from './core/modelos';
import { Planilla } from './core/planilla';

type Diferencia = Comparacion['hojas']['diferencias'][number];

/** Las dos hojas «Liq», una al lado de la otra. Se mueven juntas, y el recuadro que se apunta en una se marca en la otra. */
@Component({
  selector: 'app-dos-hojas',
  imports: [Planilla],
  template: `
    <div class="dh-barra">
      @if (hojas().diferencias.length; as n) {
        <span class="dh-mal">{{ n }} {{ n === 1 ? 'recuadro distinto' : 'recuadros distintos' }}</span>
        <span class="mf-sub">{{ hojas().iguales }} iguales</span>
        <span class="dh-ir">
          <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="saltar(-1)" aria-label="Diferencia anterior">←</button>
          <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="saltar(1)">Siguiente diferencia →</button>
        </span>
      } @else { <span class="dh-bien">✓ Los {{ hojas().iguales }} recuadros son iguales</span> }
      <p class="dh-dato" aria-live="polite">
        @if (dato(); as d) {
          <strong>{{ d.ref }}</strong> {{ d.titulo }} <span>{{ izquierda() }}: <b>{{ d.pagina }}</b></span> <span>Tu Excel: <b>{{ d.excel }}</b></span>
          @if (d.resta) { <span class="dh-mal">{{ d.resta }}</span> }
        } @else { <span class="mf-tenue">Pasá el mouse por un recuadro y se marca en las dos</span> }
      </p>
    </div>
    <div class="dh-dos">
      <section [attr.aria-label]="izquierda()"><h3>{{ izquierda() }}</h3><app-planilla simple [hoja]="hojas().pagina" [distintas]="distintas()" /></section>
      <section aria-label="Tu Excel"><h3>Tu Excel <small>{{ archivo() }}</small></h3><app-planilla simple [hoja]="hojas().excel" [distintas]="distintas()" /></section>
    </div>
    @if (hojas().diferencias.length) {
      <details class="cp-sep">
        <summary>Lista de los recuadros distintos</summary>
        <div class="mf-scroll">
          <table class="mf-tabla">
            <thead><tr><th>Recuadro</th><th>Qué es</th><th class="num">{{ izquierda() }}</th><th class="num">Tu Excel</th><th>Diferencia</th></tr></thead>
            <tbody>
              @for (d of hojas().diferencias; track d.ref) {
                <tr><td><button type="button" class="mf-btn-link" (click)="ver(d.ref)">{{ d.ref }}</button></td><td>{{ d.titulo }}</td>
                  <td class="num">{{ texto(d.pagina) }}</td><td class="num">{{ texto(d.excel) }}</td><td>{{ resta(d) }}</td></tr>
              }
            </tbody>
          </table>
        </div>
      </details>
    }
  `,
})
export class DosHojas {
  readonly hojas = input.required<Comparacion['hojas']>();
  readonly archivo = input('');
  readonly izquierda = input('La página');

  private readonly yo: HTMLElement = inject(ElementRef).nativeElement;
  protected readonly distintas = computed(() => new Set(this.hojas().diferencias.map((d) => d.ref)));
  private readonly ref = signal('');
  protected readonly dato = computed(() => {
    const ref = this.ref(), h = this.hojas();
    if (!ref) return null;
    const d = h.diferencias.find((x) => x.ref === ref);
    const en = (hoja: typeof h.pagina) => hoja.filas.flat().find((c) => c.ref === ref)?.v;
    return { ref, titulo: d?.titulo ?? '', pagina: this.texto(en(h.pagina)), excel: this.texto(en(h.excel)), resta: d ? this.resta(d) : '' };
  });
  private actual = -1;
  private moviendo = false;

  constructor() {
    // Directo en la página: son cientos de celdas y marcar tiene que ser inmediato.
    afterNextRender(() => {
      this.yo.addEventListener('mouseover', (e) => {
        const ref = (e.target as HTMLElement).closest<HTMLElement>('td[data-ref]')?.dataset['ref'];
        if (ref) this.marcar(ref);
      });
      const marcos = this.marcos();
      marcos.forEach((m, i) => m.addEventListener('scroll', () => {
        if (this.moviendo) return;
        this.moviendo = true;
        marcos[1 - i].scrollTop = m.scrollTop;
        marcos[1 - i].scrollLeft = m.scrollLeft;
        requestAnimationFrame(() => (this.moviendo = false));
      }));
    });
  }

  protected saltar(paso: number): void {
    const lista = this.hojas().diferencias;
    this.actual = this.actual < 0 ? (paso > 0 ? 0 : lista.length - 1) : (this.actual + paso + lista.length) % lista.length;
    this.ver(lista[this.actual].ref);
  }

  protected ver(ref: string): void {
    this.actual = this.hojas().diferencias.findIndex((d) => d.ref === ref);
    this.marcar(ref);
    for (const m of this.marcos()) {
      const celda = m.querySelector<HTMLElement>(`[data-ref="${ref}"]`);
      if (!celda) continue;
      const a = celda.getBoundingClientRect(), b = m.getBoundingClientRect();
      m.scrollTo({ top: m.scrollTop + a.top - b.top - (b.height - a.height) / 2, left: m.scrollLeft + a.left - b.left - (b.width - a.width) / 2 });
    }
    this.yo.querySelector('.dh-barra')!.scrollIntoView({ block: 'nearest' });
  }

  protected texto(v: string | number | null | undefined): string {
    if (v === null || v === undefined || v === '') return 'vacío';
    if (typeof v === 'number') return Number.isInteger(v * 100) || Math.abs(v) >= 1 ? escribirNumero(v) : v.toLocaleString('es-AR', { maximumFractionDigits: 6 });
    return /^\d{4}-\d\d-\d\d$/.test(v) ? v.split('-').reverse().join('/') : v;
  }

  protected resta(d: Diferencia): string {
    if (typeof d.excel === 'string' && d.excel.startsWith('#')) return 'Fórmula rota en tu Excel';
    if (typeof d.excel === 'string' || typeof d.pagina === 'string') return 'Otra fecha';
    const n = (d.pagina ?? 0) - (d.excel ?? 0);
    return Math.abs(n) < 0.025 && d.formato !== 'coef' && d.formato !== 'gral' ? 'Redondeo: ' + escribirNumero(n) : this.texto(n);
  }

  private marcar(ref: string): void {
    if (ref === this.ref()) return;
    this.yo.querySelectorAll('.dh-marcada').forEach((x) => x.classList.remove('dh-marcada'));
    this.yo.querySelectorAll(`[data-ref="${ref}"]`).forEach((x) => x.classList.add('dh-marcada'));
    this.ref.set(ref);
  }

  private marcos(): HTMLElement[] {
    return [...this.yo.querySelectorAll<HTMLElement>('.pl-marco')];
  }
}

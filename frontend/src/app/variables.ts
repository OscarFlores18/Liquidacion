import { Component, computed, input, output } from '@angular/core';
import { Variable } from './core/modelos';
import { CampoImporte } from './core/ui';

const CHACO = 906;

/** ¿Hay que mostrar el detalle? Si tiene alguna variable, o si es Chaco y todavía no se contestó. */
export const conDetalle = (j: { codigo: number; variables?: Variable[] | null }) => !!j.variables?.length || (j.codigo === CHACO && !j.variables);

/** Lo que dice la etiqueta de la tabla: «No», «−10 %», «+10 % −10 %» o que falta el porcentaje. */
export const resumen = (variables?: Variable[] | null) => {
  if (!variables?.length) return 'No';
  if (variables.some((v) => !v.porcentaje)) return 'Falta el %';
  return variables.map((v) => `${v.signo === 'resta' ? '−' : '+'}${v.porcentaje.toLocaleString('es-AR')} %`).join(' ');
};

/** Qué se le suma o se le resta al impuesto de una jurisdicción, cuánto y sobre qué. */
@Component({
  selector: 'app-variables',
  imports: [CampoImporte],
  template: `
    @if (pregunta()) {
      <div class="va-pregunta">
        <strong>¿Qué 10 % se le aplica en Chaco?</strong>
        <span>Los dos se calculan sobre el impuesto, y se pueden dar juntos.</span>
        <div class="va-opciones">
          <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="cambio.emit([adicional])">Se suma: adicional Ley 666-K</button>
          <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="cambio.emit([bonificacion])" title="Para quien cumple en término, con sede y domicilio fiscal en Chaco y ventas por debajo del tope">Se resta: bonificación Ley 2077-F</button>
          <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="cambio.emit([adicional, bonificacion])">Los dos</button>
          <button type="button" class="mf-btn-link" (click)="cambio.emit([])">Ninguno</button>
        </div>
      </div>
    }
    @for (v of variables() ?? []; track $index; let i = $index) {
      <div class="va-fila">
        <select class="mf-select mf-ajustable" [attr.aria-label]="'Se suma o se resta en ' + nombre()" [value]="v.signo" (change)="poner(i, { signo: $any($event.target).value })">
          <option value="resta" [selected]="v.signo === 'resta'">Se resta</option><option value="suma" [selected]="v.signo === 'suma'">Se suma</option>
        </select>
        <span>el</span>
        <app-importe [etiqueta]="'Porcentaje de la variable de ' + nombre()" [decimales]="2" [valor]="v.porcentaje" (cambio)="poner(i, { porcentaje: $event })" />
        <span>% de</span>
        <select class="mf-select mf-ajustable" [attr.aria-label]="'Sobre qué se calcula en ' + nombre()" (change)="poner(i, { sobre: $any($event.target).value })">
          <option value="impuesto" [selected]="v.sobre === 'impuesto'">el impuesto</option><option value="base" [selected]="v.sobre === 'base'">la base imponible</option>
        </select>
        <button type="button" class="mf-icono-btn mf-icono-btn-peligro" title="Quitar" [attr.aria-label]="'Quitar la variable de ' + nombre()" (click)="quitar(i)">✕</button>
      </div>
    }
    @if (variables()?.length && variables()!.length < 4) { <button type="button" class="mf-btn-link" (click)="cambio.emit([...variables()!, vacia])">Agregar otra</button> }
  `,
})
export class Variables {
  readonly codigo = input.required<number>();
  readonly nombre = input.required<string>();
  readonly variables = input<Variable[] | null | undefined>();
  readonly cambio = output<Variable[]>();
  protected readonly vacia = VACIA;
  protected readonly adicional: Variable = { signo: 'suma', porcentaje: 10, sobre: 'impuesto', motivo: 'adicional Ley 666-K' };
  protected readonly bonificacion: Variable = { signo: 'resta', porcentaje: 10, sobre: 'impuesto', motivo: 'bonificación Ley 2077-F' };
  protected readonly pregunta = computed(() => this.codigo() === CHACO && !this.variables());

  /** Si se cambia a mano, deja de ser la de la ley que se había elegido. */
  protected poner(i: number, parte: Partial<Variable>): void {
    this.cambio.emit(this.variables()!.map((v, n) => (n === i ? { ...v, motivo: '', ...parte } : v)));
  }

  protected quitar(i: number): void {
    this.cambio.emit(this.variables()!.filter((_, n) => n !== i));
  }
}

/** Con la que se arranca al marcar «Tiene variable». */
export const VACIA: Variable = { signo: 'resta', porcentaje: 0, sobre: 'impuesto', motivo: '' };

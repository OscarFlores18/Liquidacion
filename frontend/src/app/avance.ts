import { Component, computed, input, output } from '@angular/core';
import { Descarga, SitioDescarga } from './core/modelos';

type Estado = 'pendiente' | 'procesando' | 'ok' | 'aviso' | 'error' | 'omitido';
interface Etapa {
  nombre: string;
  estado: Estado;
  /** De 0 a 1. */
  hecho: number;
}

/** Cuántos avisos da cada bot cuando sale todo bien: con eso se estima por dónde va. */
const AVISOS: Record<string, number> = { xubio: 9, agip: 6, arba: 4, arca: 7, sifere: 9 };
const DE_ARCA = /^(Mis Retenciones|SICORE|SIRE)/;
const TEXTO: Record<Estado, string> = { pendiente: 'En espera', procesando: 'Bajando…', ok: 'Listo', aviso: 'A medias', error: 'Falló', omitido: 'Frenado' };
const FIN: Record<SitioDescarga['estado'], Estado> = { pendiente: 'pendiente', procesando: 'procesando', ok: 'ok', parcial: 'aviso', error: 'error', cancelado: 'omitido' };

/** Por dónde van los bots: en qué sitio, qué están haciendo y cuánto falta. */
@Component({
  selector: 'app-avance',
  template: `
    <section class="mf-panel av" aria-labelledby="t-avance">
      <div class="mf-panel-titulo">
        <h2 id="t-avance">{{ soloSaldo() ? (descarga().activa ? 'Consultando el saldo a favor del mes anterior' : conError() ? 'No se pudo consultar el saldo a favor' : 'Consulta del saldo a favor') : descarga().activa ? 'Bajando los archivos' : conError() ? 'Terminó, con problemas' : 'Terminó la descarga' }}</h2>
        @if (descarga().activa) {
          <span class="mf-sub">{{ aLaVista() ? 'Se abre Chrome para que veas todo lo que hace el bot. No cierres esa ventana ni toques nada: se cierra sola. Solo consulta y descarga' : 'Los bots trabajan ocultos, sin abrir Chrome: si un sitio pide algo que tenés que completar vos, se abre. Solo consultan y descargan' }}</span>
          <div class="mf-filtros"><button type="button" class="mf-btn mf-btn-rojo mf-btn-chico" (click)="frenar.emit()">Frenar los bots</button></div>
        }
      </div>
      <dl class="ej-kpis av-kpis" aria-live="polite">
        <div class="ej-kpi"><dt>Progreso</dt><dd>{{ terminadas() }} <small>de {{ etapas().length }} {{ etapas().length === 1 ? 'sitio' : 'sitios' }}</small></dd></div>
        <div class="ej-kpi av-ahora"><dt>{{ descarga().activa ? 'Haciendo ahora' : 'Lo último' }}</dt><dd>{{ ahora().que }}<small>{{ ahora().sitio }}</small></dd></div>
        <div class="ej-kpi" [class.av-kpi-error]="conError()"><dt>Con problemas</dt><dd>{{ conError() }}</dd></div>
      </dl>
      <div class="av-texto"><span class="mf-tenue">{{ soloSaldo() ? 'Avance de la consulta' : 'Avance de la descarga' }}</span><strong>{{ total() }}%</strong></div>
      <div class="mf-barra" role="progressbar" [attr.aria-valuenow]="total()" aria-valuemin="0" aria-valuemax="100" [attr.aria-label]="soloSaldo() ? 'Avance de la consulta' : 'Avance de la descarga'">
        <div class="mf-barra-relleno" [style.width.%]="total()"></div>
      </div>
      <ol class="ej-stepper" aria-label="Sitios">
        @for (e of etapas(); track e.nombre; let n = $index) {
          <li class="ej-etapa" [attr.data-estado]="e.estado">
            <span class="ej-etapa-icono" aria-hidden="true">
              @switch (e.estado) {
                @case ('ok') { ✓ }
                @case ('error') { ✕ }
                @case ('aviso') { ! }
                @case ('omitido') { – }
                @case ('procesando') { <span class="ej-spinner"></span> }
                @default { {{ n + 1 }} }
              }
            </span>
            <span class="ej-etapa-nombre">{{ e.nombre }}</span>
            <span class="ej-etapa-estado">
              @if (e.estado === 'procesando') { <span class="mf-punto mf-latido" aria-hidden="true"></span> }
              {{ soloSaldo() && e.estado === 'procesando' ? 'Consultando…' : texto[e.estado] }}</span>
          </li>
        }
      </ol>
    </section>
  `,
})
export class Avance {
  readonly descarga = input.required<Descarga>();
  readonly frenar = output<void>();
  protected readonly texto = TEXTO;
  /** El de la proyección es el único que trabaja con Chrome a la vista. */
  protected readonly aLaVista = computed(() => !!this.descarga().liquidacion?.startsWith('proy_'));
  /** Solo mira un dato: no baja ningún archivo. */
  protected readonly soloSaldo = computed(() => this.descarga().sitios.every((s) => s.clave === 'sifere'));

  protected readonly etapas = computed<Etapa[]>(() =>
    this.descarga().sitios.flatMap((s) => {
      const pasos = this.pasosDe(s);
      // ARCA y SIFERE son el mismo ingreso, pero dos sitios distintos para quien mira.
      if (s.clave === 'arca') {
        const corte = pasos.findIndex((p) => p.startsWith('Abriendo SIFERE'));
        const enArca = corte < 0 ? pasos : pasos.slice(0, corte);
        const enSifere = corte < 0 ? [] : pasos.slice(corte);
        // Lo que no dice de dónde es (por ejemplo, que se cerró Chrome) pasó donde estaba el bot.
        const malArca = s.problemas.some((p) => corte < 0 || DE_ARCA.test(p)), malSifere = s.problemas.some((p) => !DE_ARCA.test(p));
        const fin = (mal: boolean, entro: boolean): Estado => (!entro ? (s.estado === 'cancelado' ? 'omitido' : 'error') : mal ? 'aviso' : s.estado === 'cancelado' ? 'omitido' : 'ok');
        const corriendo = s.estado === 'procesando', espera = s.estado === 'pendiente';
        return [
          etapa('ARCA', espera ? 'pendiente' : corte >= 0 && corriendo ? 'ok' : corriendo ? 'procesando' : s.estado === 'ok' ? 'ok' : corte < 0 && s.estado === 'error' ? 'error' : fin(malArca, true), enArca.length / AVISOS['arca']),
          etapa('SIFERE', espera || (corriendo && corte < 0) ? 'pendiente' : corriendo ? 'procesando' : s.estado === 'ok' ? 'ok' : fin(malSifere, corte >= 0), enSifere.length / AVISOS['sifere']),
        ];
      }
      return [etapa(s.nombre, FIN[s.estado], pasos.length / (AVISOS[s.clave] ?? 6))];
    }),
  );
  protected readonly terminadas = computed(() => this.etapas().filter((e) => e.estado !== 'pendiente' && e.estado !== 'procesando').length);
  protected readonly conError = computed(() => this.etapas().filter((e) => e.estado === 'error' || e.estado === 'aviso').length);
  protected readonly total = computed(() => Math.round((this.etapas().reduce((t, e) => t + e.hecho, 0) / (this.etapas().length || 1)) * 100));
  protected readonly ahora = computed(() => {
    const ultimo = this.descarga().registro.at(-1)?.texto ?? '';
    const i = ultimo.indexOf(': ');
    if (i < 0) return { sitio: '', que: this.descarga().activa ? 'Arrancando…' : '—' };
    const enCurso = this.etapas().find((e) => e.estado === 'procesando');
    return { sitio: enCurso?.nombre ?? ultimo.slice(0, i), que: ultimo.slice(i + 2) };
  });

  private pasosDe(s: SitioDescarga): string[] {
    const inicio = s.nombre + ': ';
    return this.descarga().registro.filter((x) => x.texto.startsWith(inicio)).map((x) => x.texto.slice(inicio.length));
  }
}

/** Mientras trabaja nunca llega al final: el 100% es recién cuando terminó. */
function etapa(nombre: string, estado: Estado, parte: number): Etapa {
  return { nombre, estado, hecho: estado === 'pendiente' ? 0 : estado === 'procesando' ? Math.min(0.95, Math.max(0.05, parte)) : 1 };
}

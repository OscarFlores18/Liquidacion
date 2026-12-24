import { Component, Injectable, booleanAttribute, computed, input, model, output, signal } from '@angular/core';
import Swal from 'sweetalert2';
import { escribirNumero, leerNumero } from './formato';

/** Guarda un archivo que llegó de la API con el nombre que corresponde. */
export function guardarComo(archivo: Blob, nombre: string): void {
  const url = URL.createObjectURL(archivo);
  const a = document.createElement('a');
  a.href = url;
  a.download = nombre.replace(/[\\/:*?"<>|]/g, '');
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  // En la app de escritorio avisa ella cuando termina de guardar, con la carpeta elegida.
  if (!('pywebview' in window)) window.dispatchEvent(new CustomEvent(DESCARGA, { detail: { nombre: a.download } }));
}

/** Se bajó un archivo en el navegador: { nombre }. */
const DESCARGA = 'lq-descarga';
/** La app de escritorio terminó de guardar: { ruta } si salió bien, { error } si no. */
const GUARDADO = 'lq-guardado';
/** Los motivos de WebView2, en castellano. */
const POR_QUE: Record<string, string> = {
  FileAccessDenied: 'no hay permiso para guardar en esa carpeta: elegí otra',
  FileNoSpace: 'no queda lugar en el disco',
  FileNameTooLong: 'el nombre o la carpeta son demasiado largos',
  FileTooLarge: 'el archivo es demasiado grande para esa carpeta',
  FileTransientError: 'Windows no pudo escribirlo en ese momento',
  FileBlockedByPolicy: 'Windows bloqueó la descarga',
  FileFailed: 'Windows no pudo escribirlo',
};

interface Turno {
  clave: string;
  /** Un cartelito que se va solo; si no, una ventana que espera respuesta. */
  corto: boolean;
  abrir: () => Promise<unknown>;
}

const BOTONES = { buttonsStyling: false, reverseButtons: true, heightAuto: false, scrollbarPadding: false, topLayer: true } as const;

/**
 * Todos los avisos y las preguntas de la app, con SweetAlert2.
 * Muestra de a uno: abrir otro cierra el que está, y una pregunta cerrada así se contestaría sola. Por eso hacen cola.
 */
@Injectable({ providedIn: 'root' })
export class Avisos {
  private cola: Turno[] = [];
  private actual: Turno | null = null;

  constructor() {
    window.addEventListener(DESCARGA, (e) => this.corto(`Se descargó «${(e as CustomEvent).detail.nombre}». Está en la carpeta Descargas.`, 7000));
    window.addEventListener(GUARDADO, (e) => {
      const d = (e as CustomEvent<{ ruta?: string; error?: string }>).detail;
      if (d.ruta) this.corto(`Archivo guardado en ${d.ruta}`, 9000);
      else this.error(`No se pudo guardar el archivo${d.error ? `: ${POR_QUE[d.error] ?? 'algo falló al escribirlo'}` : ''}. Probá de nuevo.`);
    });
  }

  /** Hay una ventana esperando respuesta. */
  abierta(): boolean {
    return !!this.actual && !this.actual.corto;
  }

  listo(texto: string): void {
    this.corto(texto, 4000);
  }

  error(e: unknown): void {
    const text = e instanceof Error ? e.message : String(e);
    this.agregar({
      clave: text, corto: false,
      abrir: () => Swal.fire({ ...BOTONES, icon: 'error', titleText: 'Algo no salió bien', text, confirmButtonText: 'Entendido', customClass: { popup: 'lq-swal', confirmButton: 'mf-btn' } }),
    });
  }

  confirmar(titleText: string, text: string, boton: string): Promise<boolean> {
    const peligro = /^(Borrar|Descartar|Cortar)/.test(boton);
    return new Promise((resolver) => this.agregar({
      clave: '', corto: false,
      abrir: async () => {
        const r = await Swal.fire({
          ...BOTONES, icon: peligro ? 'warning' : 'question', titleText, text, confirmButtonText: boton, showCancelButton: true, cancelButtonText: 'Cancelar', focusCancel: true,
          customClass: { popup: 'lq-swal', confirmButton: peligro ? 'mf-btn mf-btn-rojo' : 'mf-btn', cancelButton: 'mf-btn mf-btn-suave' },
        });
        resolver(r.isConfirmed);
      },
    }));
  }

  private corto(titleText: string, timer: number): void {
    this.agregar({
      clave: titleText, corto: true,
      abrir: () => Swal.fire({ toast: true, position: 'bottom-end', icon: 'success', titleText, timer, timerProgressBar: true, showConfirmButton: false, showCloseButton: true, topLayer: true, customClass: { popup: 'lq-swal-corto' } }),
    });
  }

  private agregar(t: Turno): void {
    if (t.clave && [this.actual, ...this.cola].some((x) => x?.clave === t.clave)) return; // el mismo aviso, repetido
    // Las ventanas pasan antes que los cartelitos.
    const lugar = t.corto ? -1 : this.cola.findIndex((x) => x.corto);
    this.cola.splice(lugar < 0 ? this.cola.length : lugar, 0, t);
    if (this.actual) this.apurar();
    else void this.seguir();
  }

  /** Si hay alguien esperando, el cartelito que está a la vista le deja el lugar. */
  private apurar(): void {
    const visto = this.actual;
    if (visto?.corto && this.cola.length) setTimeout(() => this.actual === visto && Swal.close(), this.cola[0].corto ? 1500 : 0);
  }

  private async seguir(): Promise<void> {
    while ((this.actual = this.cola.shift() ?? null)) {
      const cierre = this.actual.abrir();
      this.apurar();
      await cierre;
    }
  }
}

/** Campo de importe en formato argentino. Avisa el cambio recién al salir del campo. */
@Component({
  selector: 'app-importe',
  template: `
    <input class="mf-input lq-importe" type="text" inputmode="decimal" [attr.aria-label]="etiqueta()" [attr.aria-invalid]="mal()"
      [title]="mal() ? 'No es un número' : ''" [value]="texto()" (focus)="entrar($any($event.target))" (change)="salir($any($event.target))"
      (keydown.enter)="$any($event.target).blur()" />
  `,
})
export class CampoImporte {
  readonly valor = input.required<number>();
  readonly etiqueta = input.required<string>();
  readonly decimales = input(2);
  readonly cambio = output<number>();
  protected readonly mal = signal(false);
  protected readonly texto = computed(() => escribirNumero(this.valor(), this.decimales()));

  protected entrar(campo: HTMLInputElement): void {
    campo.select();
  }

  protected salir(campo: HTMLInputElement): void {
    const n = leerNumero(campo.value, this.decimales());
    this.mal.set(n === null);
    if (n === null) return;
    campo.value = escribirNumero(n, this.decimales());
    if (n !== this.valor()) this.cambio.emit(n);
  }
}

/** Zona para soltar o elegir archivos. */
@Component({
  selector: 'app-zona',
  host: {
    '(dragover)': 'sobre($event)',
    '(dragleave)': 'encima.set(false)',
    '(drop)': 'soltar($event)',
  },
  template: `
    <button type="button" class="lq-zona" [class.lq-zona-encima]="encima()" [disabled]="ocupada()" (click)="campo.click()">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M12 16V4m0 0L7 9m5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
      </svg>
      <strong>{{ ocupada() ? 'Leyendo…' : titulo() }}</strong>
      <span class="mf-ayuda">{{ ayuda() }}</span>
    </button>
    <input #campo type="file" hidden [multiple]="varios()" [accept]="tipos()" (change)="elegir(campo)" />
  `,
})
export class Zona {
  readonly titulo = input.required<string>();
  readonly ayuda = input('');
  readonly tipos = input('');
  readonly varios = input(false, { transform: booleanAttribute });
  readonly ocupada = input(false);
  readonly archivos = output<File[]>();
  protected readonly encima = signal(false);

  protected sobre(e: DragEvent): void {
    e.preventDefault();
    this.encima.set(!this.ocupada());
  }

  protected soltar(e: DragEvent): void {
    e.preventDefault();
    this.encima.set(false);
    this.enviar([...(e.dataTransfer?.files ?? [])]);
  }

  protected elegir(campo: HTMLInputElement): void {
    this.enviar([...(campo.files ?? [])]);
    campo.value = '';
  }

  private enviar(archivos: File[]): void {
    if (archivos.length && !this.ocupada()) this.archivos.emit(this.varios() ? archivos : archivos.slice(0, 1));
  }
}

/** Usuario y clave de un sitio, en un renglón; los campos se abren para cargarla o cambiarla. La clave guardada nunca vuelve del programa. */
@Component({
  selector: 'app-cuenta',
  template: `
    <div class="cu-fila">
      <span class="cu-icono" [class.cu-icono-ok]="cargada()" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="15" r="4.5" /><path d="M11.3 11.7 20 3m-4 4 3 3m-6 0 2 2" /></svg>
      </span>
      <span class="cu-texto"><strong>{{ nombre() }}</strong>
        @if (cargada()) { <span class="cu-usuario" [title]="'Clave cargada: ' + usuario()">✓ {{ usuario() }}</span> } @else { <span class="cu-falta">Sin cargar</span> }</span>
      <button type="button" class="mf-btn-link" [attr.aria-expanded]="abierta()" [attr.aria-label]="(abierta() ? 'Cerrar ' : cargada() ? 'Cambiar ' : 'Cargar ') + nombre()" (click)="abierta.set(!abierta())">{{ abierta() ? 'Cerrar' : cargada() ? 'Cambiar' : 'Cargar' }}</button>
    </div>
    @if (abierta()) {
      <form class="cu-form" (submit)="$event.preventDefault(); enviar()">
        <input class="mf-input" type="text" autocomplete="off" [placeholder]="rotuloUsuario()" [attr.aria-label]="nombre() + ': ' + rotuloUsuario()"
          [value]="usuario()" (input)="usuario.set($any($event.target).value)" />
        <input class="mf-input" type="password" autocomplete="new-password" [placeholder]="cargada() ? 'Clave nueva' : 'Clave'" [attr.aria-label]="nombre() + ': clave'"
          [value]="clave()" (input)="clave.set($any($event.target).value)" />
        <button type="submit" class="mf-btn mf-btn-suave mf-btn-chico" [disabled]="!usuario().trim() || !clave()">Guardar</button>
      </form>
    }
  `,
})
export class CampoCuenta {
  readonly nombre = input.required<string>();
  readonly rotuloUsuario = input('CUIT de ingreso');
  readonly cargada = input(false);
  readonly usuario = model('');
  readonly guardar = output<{ usuario: string; clave: string }>();
  protected readonly clave = signal('');
  protected readonly abierta = signal(false);

  protected enviar(): void {
    this.guardar.emit({ usuario: this.usuario().trim(), clave: this.clave() });
    this.clave.set('');
    this.abierta.set(false);
  }
}

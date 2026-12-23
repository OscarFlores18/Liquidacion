import { Component, ElementRef, Injectable, booleanAttribute, computed, effect, inject, input, model, output, signal, viewChild } from '@angular/core';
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

/** Mensajes cortos abajo a la derecha y la pregunta de confirmación. */
@Injectable({ providedIn: 'root' })
export class Avisos {
  readonly lista = signal<{ id: number; texto: string; error: boolean }[]>([]);
  readonly pregunta = signal<{ titulo: string; texto: string; boton: string; responder: (si: boolean) => void } | null>(null);
  private siguiente = 0;

  constructor() {
    window.addEventListener(DESCARGA, (e) => this.mostrar(`Se descargó «${(e as CustomEvent).detail.nombre}». Está en la carpeta Descargas.`, false, 7000));
    window.addEventListener(GUARDADO, (e) => {
      const d = (e as CustomEvent<{ ruta?: string; error?: string }>).detail;
      if (d.ruta) this.mostrar(`Archivo guardado en ${d.ruta}`, false, 9000);
      else this.mostrar(`No se pudo guardar el archivo${d.error ? `: ${POR_QUE[d.error] ?? 'algo falló al escribirlo'}` : ''}. Probá de nuevo.`, true, 9000);
    });
  }

  listo(texto: string): void {
    this.mostrar(texto, false, 4000);
  }

  error(e: unknown): void {
    this.mostrar(e instanceof Error ? e.message : String(e), true, 9000);
  }

  cerrar(id: number): void {
    this.lista.update((l) => l.filter((a) => a.id !== id));
  }

  confirmar(titulo: string, texto: string, boton: string): Promise<boolean> {
    return new Promise((resolver) => {
      this.pregunta.set({
        titulo, texto, boton,
        responder: (si) => {
          this.pregunta.set(null);
          resolver(si);
        },
      });
    });
  }

  private mostrar(texto: string, error: boolean, ms: number): void {
    const id = this.siguiente++;
    this.lista.update((l) => [...l, { id, texto, error }]);
    setTimeout(() => this.cerrar(id), ms);
  }
}

@Component({
  selector: 'app-avisos',
  template: `
    <div class="lq-toasts" aria-live="polite">
      @for (a of avisos.lista(); track a.id) {
        <div class="mf-aviso lq-toast" [class.mf-aviso-error]="a.error" [class.mf-aviso-ok]="!a.error" [attr.role]="a.error ? 'alert' : null">
          <span>{{ a.texto }}</span>
          <button type="button" class="mf-icono-btn" (click)="avisos.cerrar(a.id)" aria-label="Cerrar el aviso">✕</button>
        </div>
      }
    </div>
    @if (avisos.pregunta(); as p) {
      <dialog #dialogo class="mf-dialogo lq-pregunta" aria-labelledby="t-pregunta" (cancel)="p.responder(false)">
        <h2 id="t-pregunta">{{ p.titulo }}</h2>
        <p class="mf-sub">{{ p.texto }}</p>
        <footer>
          <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" autofocus (click)="p.responder(false)">Cancelar</button>
          <button type="button" class="mf-btn mf-btn-rojo mf-btn-chico" (click)="p.responder(true)">{{ p.boton }}</button>
        </footer>
      </dialog>
    }
  `,
})
export class PanelAvisos {
  protected readonly avisos = inject(Avisos);
  // showModal encierra el foco adentro y cierra con Escape.
  private readonly dialogo = viewChild<ElementRef<HTMLDialogElement>>('dialogo');

  constructor() {
    // Con un efecto se abre siempre, también si la pregunta no viene de un clic (la hace un bot al frenar).
    effect(() => {
      const d = this.dialogo()?.nativeElement;
      if (d && !d.open) d.showModal();
    });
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

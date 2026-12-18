import { Component } from '@angular/core';
import { Comparador } from './comparador';

/** Armar la «Liq» solo con un Excel, para ver que el archivo sale bien. No guarda nada. */
@Component({
  selector: 'app-probar',
  imports: [Comparador],
  template: `<app-comparador />`,
})
export class Probar {}

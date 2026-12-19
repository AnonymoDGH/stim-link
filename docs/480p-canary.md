# 480p: diseño de una prueba, no un modo disponible

| Elemento | Tamaño inicial | Motivo |
|---|---|---|
| Vídeo codificado y decodificado | 640×448 a 30 fps nominales | Conserva el flujo, el presupuesto host y las texturas NTSC existentes. |
| Superficie activa | 720×480 CT32 × 2; paso físico 768 píxeles | El temporizado tiene 1440 relojes horizontales y x2 de ampliación. GS FBW = 12, tanto al dibujar como al mostrar. |
| Rectángulo del vídeo | 640×448, centrado en (40,16) | Primera prueba 1:1; bordes negros, no pretende llenar ni calibrar la relación de aspecto. |
| Escaneo CRT | HDTV 480p (0x50), no entrelazado | Usar el enum del SDK, no pasar 0x50 como enum. |

El [SDK: API y enumeración](https://github.com/ps2dev/ps2sdk/blob/master/ee/graph/include/graph.h) y su
[implementación GS](https://github.com/ps2dev/ps2sdk/blob/master/ee/graph/src/graph_mode.c) permiten usar
`graph_set_mode(GRAPH_MODE_NONINTERLACED, GRAPH_MODE_HDTV_480P, GRAPH_MODE_FRAME, GRAPH_DISABLE)` y
`graph_set_screen(0, 0, 720, 480)`. El cálculo de magnificación/ventana no hace seguro un paso físico de
640. Seleccionar el segundo circuito progresivo (`graph_set_framebuffer(1, addr, 768, GS_PSM_32, 0, 0)`);
no usar la ruta filtrada de 480i/576i ni esperar paridad de campo. Mantener Y/C, mapa de macroblocks,
decodificación y cabecera PS2V en 640×448. Ver [prueba de modos de gsKit](https://github.com/ps2dev/gsKit/blob/master/examples/modetest/modetest.c).

`python link/tools/gs_budget.py --mode 480p-estimate` deja 966,5 KiB libres estimados en menú
y 739 KiB en reproducción. Son fases separadas y la cifra no mide ancho de banda. En el enlace la meta inicial
sigue siendo el perfil NTSC a 30 fps: comparar exactamente la misma sesión SD, el mismo preset y captura;
medir KiB/s aceptados, p95 de cola, p95 de confirmación UDP, reintentos y cortes de audio. Cambiar el CRT no
debe elevar la tasa del codificador por sí mismo.

## Orden de implementación y comprobación
1. Mantener menú, auto y configuración persistente sin cambios. Agregar una prueba temporal de barras y bordes
   que empiece en 480i/576i seguro, solo por acción expresa; volver automáticamente a SD al no confirmar.
   Probar sobre componente/YPbPr en un equipo conocido; ni el ajuste de la PS2 ni un adaptador implica EDID,
   soporte real o imagen. No añadir este modo a la detección automática.
2. Validar en PS2 física foto de bordes y patrón alterno, ambas posiciones de framebuffer, señal
   estable y restauración de modo/vídeo al salir. Cerrar cualquier DMA pendiente antes de devolver
   superficies al asignador. No reutilizar la espera de paridad de SD ni el dibujo por bandas de 720p.
3. Solo entonces habilitar una opción experimental de reproducción. Introducir parámetros explícitos del
   CRT, ventana y paso físico en el reproductor en vez de inferirlos de la altura codificada. Posicionar
   **las cinco pasadas** en el interior y limpiar bordes de ambos buffers. No subir a 60 fps de captura
   por ser progresivo; comparar 480i de referencia con iguales fuentes/bitrate.
4. Repetir arranque, salida de juego, pérdida de LAN y vuelta a menú. Registrar modelo de PS2, cable,
   TV/adaptador, frecuencia medida, tearing, color/bordes y audio. No publicitar 480p antes de esas pruebas.

En esta revisión se separaron los campos de negociación, superficie y salida del menú existentes y se
añadió un cálculo prospectivo de memoria. No se activa 480p ni se cambia la ruta de reproducción.

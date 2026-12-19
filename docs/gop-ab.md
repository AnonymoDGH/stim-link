# Comparación GOP de Stim Link, sin consola

Desde el directorio del repositorio con FFmpeg y GCC:

```sh
gcc -O2 nuld-av/tools/psvpack.c -o /tmp/stim-psvpack
python nuld-av/tools/bench_gop.py --psvpack /tmp/stim-psvpack > gop-benchmark.json
```

Cada escena dura 12 segundos a 30 fps. Cada variante usa la misma referencia
YUV420p a 640×448, matriz BT.709, rango de vídeo y filtro balanced.
Se reaplica el encoder software real con el mismo presupuesto nominal (4,5 Mb/s);
el filtro de calidad no vuelve a ejecutarse al codificar. El benchmark verifica
el recuento de cuadros PS2V y de mediciones antes de promediar [SSIM de luma](https://ffmpeg.org/ffmpeg-filters.html#ssim).
El JSON conserva tamaños reales del formato PS2V, I/P por separado y picos de
100 y 266,7 ms. No incluye audio, UDP ni retransmisiones. No mide imagen CRT,
latencia, sincronización, Quick Sync, velocidad de la PS2 ni compatibilidad del IPU.

| Escena | GOP | Mb/s PS2V | Pico en 100 ms | SSIM Y p05 |
|---|---:|---:|---:|---:|
| Cuadrícula | 10 s | 0,97 | 7,02 | 0,9944 |
| Cuadrícula | 2 s | 1,15 | 7,26 | 0,9948 |
| Cuadrícula | 1 s | 1,43 | 7,26 | 0,9950 |
| Movimiento + ruido | 10 s | 4,65 | 7,46 | 0,9658 |
| Movimiento + ruido | 2 s | 4,64 | 7,46 | 0,9678 |
| Movimiento + ruido | 1 s | 4,63 | 7,46 | 0,9679 |
| Cortes | 10 s | 4,57 | 5,97 | 0,9957 |
| Cortes | 2 s | 4,57 | 5,97 | 0,9956 |
| Cortes | 1 s | 4,57 | 6,19 | 0,9952 |

Estos números no prueban una mejora universal. Bajar de 10 a 1 s aumentó
aprox. 47% el tráfico medio en la cuadrícula y casi nada en las otras escenas.
Usaría 2 s como primer candidato A/B con Ethernet real y compararía colas y
reenvíos con 10 s antes de cambiar el valor por defecto. El intervalo nominal
no garantiza el tiempo de recuperación; los cortes también generan cuadros I.

# Capacidad de envío: estimación del host, no prueba del cable

Generar una secuencia de unidades PS2V con `bench_gop.py --trace` (ver
[gop-ab](gop-ab.md)) y pasar el archivo JSON:

```sh
python nuld-av/tools/bench_link_budget.py gop-trace.json > link-budget.json
```

Los tamaños corresponden a la salida del empaquetador; se les suma un
encabezado inicial de 64 bytes y, por omisión, audio periódico MP2 de
192 kb/s (592 bytes en PS2V por 24 ms contando sus dos cabeceras). El modelo
reproduce una cola FIFO a 30 fps nominales. Calcula p50/p95/p99/máximo de
espera de un cuadro completo antes de empezar a enviarlo y de su edad
al terminar; se distinguen de la edad real observada por `--queue-stats`.

El perfil de 10 Mb/s solicita 1000 KiB/s; su ajuste dinámico puede bajar
hasta 2/3 de ese valor. El modelo reporta ambos extremos y separa 2600
KiB/s como referencia de enlace rápido. `ideal_fill` cobra solo por byte:
es un caso optimista de coalescencia. `isolated_units` redondea cada
cuadro y unidad de audio a datagramas de 1408 B: cada envío exitoso sí
consume esa cantidad de crédito de pacing en fastsrv, incluso si es corto.
Con todos los datagramas llenos, 1000 KiB/s consumen ~8,61 Mb/s físicos
asumiendo IPv4 y Ethernet sin etiquetas, contando preámbulo, FCS e
intervalo de trama, pero no feedback o tráfico ajeno.

No son cotas del rendimiento real de la PS2: faltan ventanas ACK, errores,
reenvíos, jitter, ráfagas de captura, ancho de banda efectivo y coste de
decodificación. Tampoco se modela el reinicio por cola excesiva; se muestra
la cola que habría crecido sin ese corte. No escoger un ajuste por una sola
escena o un P95: conservar también máximos y usar en consola la misma
duración, preset y cable antes de decidir.

## Ejemplo de esta ejecución, movimiento con GOP de 2 s

| Presupuesto del encoder | Piso del pacing, carga ideal | Piso del pacing, unidades aisladas |
|---|---:|---:|
| 4,5 Mb/s | 5,9 ms p95; 2 cuadros esperando máx. | 28,4 ms p95; 2 cuadros esperando máx. |
| 5,5 Mb/s | 857,3 ms p95; 25 cuadros esperando máx. | 1.757 ms p95; 48 cuadros esperando máx. |

A 1000 KiB/s nominales, ambos dieron p95 de espera de 0 ms en el modelo,
no cero latencia de la imagen. La prueba de laboratorio apoya ensayar
4,5 Mb/s si el enlace real cae al piso con frecuencia; no cambiar el
valor por omisión por esta simulación.

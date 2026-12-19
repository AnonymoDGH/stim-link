# Comparar dos pruebas reales de Stim Link

Usar una sola sesión de vídeo por archivo y la misma consola, conexión,
escena (idealmente una repetición), resolución, FPS, preset, capturador,
encoder, audio y duración. Cambiar solo lo que se compara. Ejemplo PowerShell,
desde la carpeta de Stim Link, para comparar GOP experimental contra el actual:

```powershell
.\Iniciar.bat --queue-stats --transport-stats --gop-seconds 10 2>&1 | Tee-Object -FilePath A.log
.\Iniciar.bat --queue-stats --transport-stats --gop-seconds 2 2>&1 | Tee-Object -FilePath B.log
python nuld-av/tools/export_ab.py A.log B.log > comparacion.json
python nuld-av/tools/export_ab.py A.log B.log --csv > comparacion.csv
```

Ejecutar cada configuración por separado. Esperar unos segundos de arranque,
reproducir la misma escena al menos tres minutos, salir del vídeo desde la
PS2 para que se emita el resumen y después detener el servidor. Alternar el
orden en una segunda repetición (A/B y B/A). Anotar fuera del log qué cambió,
exactamente cuándo hubo un congelamiento/corte y si la TV perdió señal.

El exportador no abre conexiones ni modifica los logs. En la salida no incluye
IPs, nombres, rutas ni líneas arbitrarias. Solo extrae métricas numéricas; es
preferible compartir el JSON/CSV, no A.log/B.log. Compatible con UTF-8 (con o
sin BOM) y UTF-16 con BOM. Señala muy pocos intervalos, falta de resumen final,
sesiones múltiples o duraciones notablemente desiguales.

- Las ventanas de cola y UDP no están sincronizadas: sus índices no son marcas
  de tiempo. El último bloque UDP puede ser más corto. No promediar percentiles;
  los resúmenes muestran el peor p95 **de una ventana**, no un p95 de toda la sesión.
- Cola: del fin de empaquetado al primer retiro en el PC. Los descartes no
  entran al cálculo; mirar junto a cortes, profundidad y descartes de cierre.
  `restarts` en la línea de cola es acumulativo para recuperaciones por rezago.
- UDP: tiempo del envío original a su confirmación acumulativa para datagramas
  sin reenvío; no ping, ni tiempo de pantalla. `n/timed` refleja muestras retenidas
  y elegibles. La fracción reenviada no equivale a pérdida Ethernet.
- Para comparar imagen/audio, usar fotos o el mismo vídeo de referencia y una
  prueba de flash/clic. Estas cifras no verifican ni el GS ni la latencia de mando.
- Recuperación: con `--queue-stats`, la serie `recovery` mide desde desbordar la
  cola hasta encolar el próximo cuadro I tras reiniciar la captura. No mide el
  congelamiento que vio el jugador. Un intento abierto al salir se indica como
  incompleto y no se cuenta como cero. Sin intentos completados no hay p95.

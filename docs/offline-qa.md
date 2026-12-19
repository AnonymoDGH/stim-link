# Pruebas de regresión sin PS2 conectada

Desde el clon, con Python 3, GCC nativo y FFmpeg en PATH:

```sh
python verify_offline.py
```

Se compila un empaquetador nativo temporal para comprobar imagen y bytes PS2V
con FFmpeg software. Las pruebas C construyen la selección de modos de salida
con OSD simulado y la negociación de vídeo con SIF simulado. También se
verifican el menú/CLI, la cola de audio/vídeo, el pacing, la telemetría, los
presupuestos de VRAM y los exportadores. El empaquetador de pruebas se elimina
al salir; no se instala ni modifica el binario de la consola.

Para incluir el flujo completo de distribución, primero generar
`dist/link.elf` con el SDK y compilar `psvpack.exe` para Windows x64, luego:

```sh
python verify_offline.py --windows-packer dist/psvpack.exe
```

Verifica la estructura y CRC del ZIP, abre la ayuda de los scripts
extraídos y comprueba que un empaquetador inválido no sobrescriba el ZIP.
No ejecuta captura de Windows, Quick Sync, el ejecutable Windows ni el ELF
en PS2. La validación real sigue los pasos de [captura A/B](capture-ab.md).

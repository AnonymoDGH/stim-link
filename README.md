# Stim Link

Cliente de streaming PC → PlayStation 2 basado en **NULD Link** y **NULD AV** de Daniel Noé
(`danielnuld/nuld-link` y `danielnuld/nuld-av`), con mejoras propias para adaptar la salida de vídeo a la
configuración de la consola y corregir varios fallos del cliente PS2 y del servidor PC.

## Créditos y licencias

- **NULD Link** (cliente PS2 y servidor PC): © Daniel Noé, `https://github.com/danielnuld/nuld-link`, **GPLv3**
  (ver `link/LICENSE`).
- **NULD AV** (reproductor PS2, `netring.irx` y herramientas PC): © Daniel Noé,
  `https://github.com/danielnuld/nuld-av`, **MIT** (ver `nuld-av/LICENSE`).

Stim Link conserva ambos proyectos como base y mantiene sus licencias y avisos de copyright. Los cambios
propios están descritos abajo y en el historial de git.

## Detección de vídeo («¿cuánto soporta la TV?»)

**Limitación real:** la PS2 no tiene EDID/DDC ni forma de preguntar a la TV qué modos acepta. Lo único que
sabe la consola es:

1. Su **configuración OSD** (`GetOsdConfigParam` → `ConfigParam`):
   - `screenType`: `4:3`, `full` o `16:9`.
   - `videoOutput`: salida RGB/SCART (`RGB`) o por componentes (`component`).
2. Su **región** (nombre de ROM): consola NTSC o PAL.

Con eso, en modo automático Stim Link elige la opción más compatible:

| Ajuste PS2 | Salida elegida |
|---|---|
| Componentes + pantalla 16:9 | **720p** (1280×720, como el NULD Link original) |
| Cualquier otro caso (RGB/AV, 4:3 o full) | **SD entrelazado**: 480i en NTSC o 576i en PAL |

En SD el cliente pide al PC el tamaño exacto de la trama:
- TV 16:9: 640×448 (NTSC) o 640×512 (PAL) anamórfico, llena la pantalla.
- TV 4:3: 640×448 / 640×512 con el contenido 16:9 en 3/4 de la altura y bandas negras arriba y abajo.
- El menú y la pantalla de carga se dibujan con la misma relación de aspecto y escalado.

La etiqueta del modo (por ejemplo `TV: 480i (SD NTSC 4:3, bandas)`) aparece en la pantalla de conexión y en
`mass0:/link.txt` / puerto serie, junto con los valores OSD detectados y el motivo de la decisión.

### Forzar el modo

Si tu TV admite 720p por componentes pero la PS2 está configurada en 4:3, o al contrario quieres forzar SD,
añade a `mass0:/nuld/config.ini`:

```ini
[video]
modo = auto      ; auto | 720p | 480i | 576i | sd
aspecto = auto   ; auto | 16:9 | 4:3
```

`modo = 720p` fuerza 1280×720 aunque la configuración OSD sea RGB/4:3 (necesita cable por componentes y una TV
compatible). Si con 720p ves «sin señal», deja `modo = auto` o prueba `480i`/`576i`.

## Cambios respecto a NULD Link / NULD AV

### Cliente PS2 (`link/` y `nuld-av/`)

- **Detección y adaptación de vídeo** (`link/video.c`, `link/video.h`): lectura de `ConfigParam` y región antes de
  inicializar el GS; selección 720p / SD 480i / SD 576i; registro en `link.txt` y aviso visible.
- **Motor gráfico adaptable** (`link/gfx.c`): el lienzo de 1280×720 se escala al framebuffer SD (640×448 o
  640×512); framebuffer, modo entrelazado, filtro de parpadeo y letterbox 4:3; el camino de 720p queda igual.
- **Reproductor SD en `nuld-av/src/nav.c`**:
  - Acepta 640×448 / 640×512 además de 1280×720.
  - Dos framebuffers de 32 bits (cabe en los 4 MB del GS) con doble búfer y volteo en el siguiente vertical
    blank, en lugar de perseguir el haz banda a banda.
  - `chain_build` admite 640 px de ancho y dibuja una sola tira horizontal en SD (mitad de trabajo).
  - CLUTs y conversión BT.709 iguales que en 720p.
- **Nueva petición al servidor** (`nuld-av/src/navnet.c`, `include/nuldav.h`): `nav_net_open_size()` añade
  `WxH` y `l` (letterbox) a la petición `fast ...`; los servidores antiguos ignoran los tokens extra.
- **Correcciones de red**:
  - `navnet.c`: el ACK del anillo solo avanza si el RPC al IOP tuvo éxito; `nav_net_gaps()` devuelve 0 por TCP
    (antes devolvía el código de error de `recv`).
  - `iop/netring/netring.c`: si falla `lwip_connect` o `CreateThread` tras instalar el hook de smap, se
    desregistra el hook, se limpia `f_on` y se cierra el socket (antes el módulo quedaba atascado).
- **Correcciones en `link/link.c`**:
  - `get_body()` más robusto con cabeceras repartidas y piezas grandes; no escribe si el destino es `NULL`/0
    (antes `/launch/<n>` usaba el mismo búfer como origen y destino con tamaño 0).
  - Al salir de un stream se envía un paquete neutro de mando para soltar botones en el PC.
  - El splash se redibuja correctamente si `[video]` cambia el modo tras leer `config.ini`.

### Servidor PC (`link/server/link.py`, `nuld-av/tools/livesrv.py`, `fastsrv.py`)

- `fastsrv.py` pasa a `open_stream` todos los tokens de la petición.
- `link.py` interpreta `play [once] [WxH] [l]` y crea el `Live` con el tamaño pedido; sin tokens (PS2 antiguo)
  sigue usando 1280×720.
- `livesrv.py` escala la captura a `WxH`; con letterbox escala a 640×(3/4 de la altura) y rellena con bandas
  negras (`pad`). En SD con Quick Sync usa el codificador QSV con filtros software si hay letterbox.

## Estructura

```
Stim Link/
  link/          cliente PS2 + servidor PC (fork de nuld-link, GPLv3)
  nuld-av/       reproductor PS2 + herramientas PC (fork de nuld-av, MIT)
  dist/          artefacto compilado link.elf (ignorado por git)
  build.sh       compilación con el toolchain ps2dev
```

## Compilar

Con ps2dev (ps2sdk + gsKit) en el `PATH` y las variables `PS2DEV`, `PS2SDK`, `GSKIT`:

```sh
./build.sh
```

El resultado es `link/link.elf`. En Windows con WSL1/WSL2 se puede usar el mismo script desde la ruta
`/mnt/c/.../Stim Link/build.sh`.

## Uso

1. Copia `link/link.elf` a `E:/APPS/Link/link.elf` en el USB de la PS2.
2. En el PC ejecuta el servidor (`link/server/link.py`, o el bundle actualizado `NULD-Link-2.0/start.bat`)
   con `nuld-av/tools` al lado.
3. En `E:/nuld/config.ini` configura `[link] servidor` y `[red]` como antes.

## Estado de pruebas

- Compilación completa de `libnuldav.a`, `netring.irx` y `link.elf` con el toolchain ps2dev: correcta.
- Servidor PC probado con una petición UDP `fast 500 play 12345 640x448 l`: responde con cabecera
  `psv ... 640 448` y la ruta de letterbox de `livesrv.py` funciona.
- Pendiente de probar en la PS2 física: el enlace Ethernet del equipo seguía negociando a 10 Mbps half duplex
  (`Error de red -2` en `link.txt`), por lo que el cliente no llega a abrir el stream.

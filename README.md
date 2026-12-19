<h1 align="center"><img src="docs/readme/stim-link.png" alt="Stim Link" width="100%"></h1>

<p align="center">
  <strong>Juega a los títulos de tu PC desde una PlayStation 2 con el DualShock 2.</strong><br>
  Windows ejecuta el juego y envía vídeo y sonido por Ethernet. El mando de la PS2 controla el juego en el PC.
</p>

<p align="center">
  <a href="https://github.com/AnonymoDGH/stim-link/releases"><strong>Descargar para Windows y PS2</strong></a>
  &nbsp; · &nbsp; <a href="#instalación">Instalación</a>
  &nbsp; · &nbsp; <a href="#mando">Mando</a>
  &nbsp; · &nbsp; <a href="#imagen">Imagen</a>
  &nbsp; · &nbsp; <a href="#compilar-y-empaquetar">Compilar</a>
</p>

## El menú de Stim Link

Pulsa **SELECT** para alternar entre lista y mosaico. Elige un juego con la cruceta o el stick izquierdo y pulsa **Cruz** para abrirlo.

| Biblioteca · Vista de lista | Mosaico · Seis entradas por página |
| :---: | :---: |
| [![Lista de juegos con la portada del escritorio](docs/readme/menu.png)](docs/readme/menu.png) | [![Mosaico con Roblox Player seleccionado](docs/readme/mosaico.png)](docs/readme/mosaico.png) |
| **Cuadrado · Perfil de imagen** | **Cuadrado · Interpolación x2** |
| [![Perfil Compuesto para el cable de vídeo amarillo](docs/readme/imagen.png)](docs/readme/imagen.png) | [![Ajuste experimental de interpolación x2 a 60 fps](docs/readme/ritmo.png)](docs/readme/ritmo.png) |
| **Cuadrado · Interpolación x3** | **Cuadrado · Contador de FPS** |
| [![Interpolación x3: captura a 20 fps y genera dos cuadros por cada uno real](docs/readme/ritmo-x3.png)](docs/readme/ritmo-x3.png) | [![Contador de FPS activado en el panel de imagen](docs/readme/contador.png)](docs/readme/contador.png) |
| **Inicio · Conexión al PC** | **Triángulo · Prueba de TV** |
| [![Conexión de red con salida 480i NTSC en formato 16:9](docs/readme/inicio.png)](docs/readme/inicio.png) | [![Patrón de ajuste con marco, círculo, barras de color y escala de grises](docs/readme/patron.png)](docs/readme/patron.png) |

*Abre cada imagen para verla en grande. Estas vistas previas se generaron en PC con el [código del menú](link/menu.c) y un catálogo de ejemplo. La imagen en tu TV dependerá del cable y del modo de vídeo.*

## Instalación

Descarga **Stim-Link.zip** de la [última versión de prueba](https://github.com/AnonymoDGH/stim-link/releases) y descomprímelo en el PC.

1. Usa una red de confianza. El ejemplo de cable directo usa PC `192.168.10.1` y PS2 `192.168.10.2`, máscara `255.255.255.0`. El protocolo no cifra ni autentica la sesión. No expongas los puertos a Internet.
2. En el PC necesitas Python 3, FFmpeg en PATH, ViGEmBus para el mando y `python -m pip install vgamepad soundcard numpy pillow`. El paquete incluye `psvpack.exe`. Para esta configuración, abre **Iniciar.bat** una sola vez. Usa TCP y UDP 8099 y UDP 8098. El lanzador solo admite la IP de la PS2 del ejemplo. Para otra, ejecuta `Iniciar.bat --client DIRECCION_DE_LA_PS2`.
3. Copia `PS2/APPS/StimLink` a `APPS/StimLink` del USB FAT32. Si actualizas la entrada anterior, también puedes poner `link.elf` y `title.cfg` en `APPS/Link`. Basta una de las dos rutas. Conserva `nuld/config.ini`. Para una instalación nueva, adapta `config.example.ini` y guárdalo como `nuld/config.ini`. El cliente también lee `orbit/config.ini` como alternativa.
4. Abre Stim Link. Selecciona **Escritorio** o un juego y pulsa **Cruz**. Roblox Player aparece si Windows tiene su acceso directo instalado. Si ya está abierto se intenta recuperar su ventana. El PC debe tener la sesión iniciada. Cada experiencia decide si es compatible con mando.

Al terminar, cierra el servidor con Ctrl+C. Si lo arrancaste en segundo plano, termina solo el proceso de Python que ejecuta `Stim Link\link\server\link.py`. En el repositorio se puede ejecutar `python link/server/link.py --client 192.168.10.2` tras compilar el empaquetador (ver abajo). Sin `--client` el servidor admite todos los orígenes que permita el cortafuegos.

## Mando

| Acción | Control |
| --- | --- |
| Elegir juego o cambiar de página | Cruceta o stick izquierdo; L1 / R1 para cinco juegos en lista o seis en mosaico |
| Cambiar entre lista y mosaico | SELECT |
| Abrir un juego o aplicar un ajuste | Cruz |
| Ajustar imagen | Cuadrado; arriba/abajo para elegir la fila e izquierda/derecha para cambiar el valor |
| Comprobar recorte, niveles de gris, color y proporciones | Triángulo |
| Cancelar o cerrar la prueba de TV | Círculo |
| Volver de la transmisión al menú | L1 + L2 + R1 + R2 + Triángulo |
| Salir del cliente | L1 + L2 + R1 + R2 + START |

Windows reconoce el DualShock 2 como un mando de Xbox 360. En juego: Cruz = A, Círculo = B, Cuadrado = X y Triángulo = Y. L2 y R2 son digitales. Los dos sticks tienen una zona muerta de 10 pasos. El PC suelta los controles tras 250 ms sin un paquete nuevo y descarta paquetes duplicados o atrasados.

## Imagen

- **Automático:** usa la elección del servidor, `--picture balanced` por defecto. Los ajustes del menú duran hasta cerrar el ELF.
- **Equilibrado:** en SD reduce la imagen con bicúbico y refuerzo leve de luminancia. En HD con Quick Sync usa el escalado de la GPU.
- **Detalle:** Lanczos y algo más de nitidez. Prueba este perfil para leer el escritorio. Puede aumentar la carga del PC o marcar halos.
- **Movimiento:** suaviza bordes; usa la ruta rápida de GPU cuando es posible. No aumenta los FPS.
- **Clásico:** referencia con escalado básico. Sigue usando las correcciones de color y los límites de transmisión actuales.
- **Compuesto:** filtro para el cable amarillo. Suaviza la variación entre líneas y las transiciones de color, con un refuerzo horizontal leve del brillo.
- **Adaptativo:** escalado spline y nitidez adaptativa al contraste (CAS) sobre luminancia. Puede acentuar los bloques de compresión.

**Para vídeo compuesto NTSC**, empieza por Compuesto, Normal 30 y Auto. Compara con Adaptativo a la misma cadencia si el texto se ve blando. La entrada amarilla sigue recibiendo 480i aunque la TV pueda mostrar 720p. El blanco y el rojo son de audio. Para 720p se necesita una ruta de vídeo compatible desde la PS2, por ejemplo un cable de componentes YPbPr conectado a una entrada que acepte ese modo.

En SD, la segunda fila elige el ritmo de imagen. Los modos con generación son experimentales:

- **Normal**: 30 imágenes reales por segundo en NTSC o 25 en PAL, sin generación.
- **Captura directa**: pide al PC 60 (NTSC) o 50 (PAL) imágenes reales por segundo. Depende de los recursos disponibles y de la cadencia del juego.
- **Interpolación x2**: captura 30 o 25 imágenes y mezcla cada pareja para crear el intermedio, hasta 60 o 50. Puede dejar estelas y añadir retardo.
- **Interpolación x3**: solo en NTSC a 60 Hz. Captura 20 imágenes reales y genera dos intermedias por cada una: 60 imágenes de salida, 20 reales y 40 generadas. Deja más margen de captura al PC. No aparece en PAL de 50 Hz.
- **Selectiva x2**: como x2, pero con un umbral de escena más bajo (3 en vez de 7). Ante cambios bruscos de luminancia, como flashes o cortes, prefiere repetir la imagen real en lugar de mezclarla; reduce estelas en esos cambios a costa de algo de tirón.

La generación usa [framerate de FFmpeg](https://ffmpeg.org/ffmpeg-filters.html#framerate): mezcla imágenes consecutivas y detecta cortes, pero no sigue el movimiento de los objetos. No es IA, DLSS ni interpolación por compensación de movimiento. La salida sigue entrelazada, con un campo por imagen a la cadencia alta. Más imágenes por segundo dejan menos bits por cuadro. Si el servidor fija `--fps`, prevalece ese valor y se desactivan los modos de generación pedidos por el menú.

En la tercera fila, **Auto** limita el vídeo SD a 5,5 Mbit/s; **6,2** permite probar más detalle si la red lo sostiene. **4,5** y **3,5** dejan más margen para los reenvíos. El tope real también depende de `--rate` y del ritmo de red. Se aplica con Cruz y se descartan los cambios con Círculo. En HD se muestran el perfil y el contador. Actualiza juntos el servidor y el ELF: el menú compacta perfil, ritmo, límite y contador en la misma petición.

En SD, la cuarta fila es **Contador FPS**; en HD, la segunda. Con izquierda y derecha se elige Oculto o Visible; se aplica con Cruz. El contador superpone arriba a la derecha algo como `60.0 FPS  +30.0 gen`: la primera cifra es la cadencia real de imágenes que está produciendo el servidor del PC y la segunda, cuántas son generadas (la mitad en x2, dos tercios en x3 y ninguna sin generación). Se dibuja después de interpolar para que el texto no herede estelas. Es un texto incrustado en el vídeo, no un OSD del GS: no mide los campos de la TV ni las pérdidas de red en la PS2, y en HD puede forzar la ruta de CPU. Con `--fps-counter` en el servidor se activa aunque el ELF no lo pida. En Selectiva, las posiciones intermedias que caen en un corte se muestran como repetición, pero se cuentan como generadas porque ocupan un tiempo interpolado.

El juego y la TV se benefician del modo Juego y del zoom desactivado. Si el círculo del patrón queda ovalado, revisa el formato de la TV y `aspecto`. Para leer texto en SD suele ayudar aumentar la interfaz dentro del juego.

La PS2 no tiene EDID: se usa el ajuste de salida y pantalla de la consola y la región de la ROM. No se puede detectar el cable real ni la resolución máxima de la TV. `Full` se interpreta aquí como panorámico. **No fuerces 720p por vídeo compuesto.**

| Modo automático | Imagen enviada | Cadencia predeterminada |
| --- | --- | --- |
| RGB/AV NTSC o SD NTSC | 640×448, salida 480i | 30 fps |
| RGB/AV PAL o SD PAL | 640×512, salida 576i | 25 fps |
| Componentes y pantalla Full o 16:9 | 1280×720, salida 720p | 30 fps |

`[video] modo = auto | sd | 480i | 576i | 720p`. Para 720p necesitas componentes o adaptador compatible y una TV que acepte la señal. Si la pantalla queda negra con componentes, prueba a forzar SD. `aspecto = auto | 16:9 | 4:3` controla el formato SD: 16:9 anamórfico o bandas para 4:3. `--no-letterbox` ignora la indicación de bandas de un cliente antiguo. `[ui] idioma = es | en`, `fondo_pc = 1` usa el fondo del escritorio como portada. `[link] directo = 1` salta el menú al arrancar.

El enlace de 10 Mbit/s usa un ritmo de transporte de 1000 KiB/s. Cuando NetMan desconoce la velocidad, se asumen 1000 KiB/s para SD y 2600 para HD. A 100 Mbit/s se usan 2600. `kbs = 0` selecciona esta política; manualmente admite 500–3000. El servidor limita el vídeo según el ritmo anunciado por el ELF y reserva margen para audio, datos PS2V y reenvíos. Límite MPEG-2: 5,5 Mbit/s en SD (6,2 opcional) y 16 en HD (12 por defecto en HD), antes de reducirlo por red. No equivale al caudal total. Si hay cortes en la red directa, prueba `Iniciar.bat --rate 4M`. Sin Intel Quick Sync: `Iniciar.bat --grab gdigrab --encoder mpeg2video`. Otras opciones: `--fps 24|25|30`, `--no-audio`, `--fps-counter`, `--picture balanced|detail|smooth|classic|composite|adaptive`.

### Diagnóstico y ajuste experimental
- `Iniciar.bat --check-video 640x448` comprueba en Windows si la captura y el encoder producen una imagen MPEG-2. No abre el servidor, inicia audio ni prueba PS2V, Ethernet o la consola. Admite también `640x512` y `1280x720`. Si falla Quick Sync, compara con `--grab gdigrab --encoder mpeg2video`.
- `Iniciar.bat --check-packer` prueba FFmpeg y el empaquetador PS2V con seis cuadros sintéticos, sin capturar pantalla ni abrir conexiones.
- `Iniciar.bat --queue-stats` imprime p50/p95/p99 del tiempo que espera un cuadro PS2V **en el host**, desde el empaquetador hasta su primera lectura por la ruta de transporte. No mide la latencia del mando, del enlace, de la PS2 ni del televisor.
- `Iniciar.bat --transport-stats` muestra datagramas de vídeo nuevos/retransmitidos, retrocesos y p50/p95 desde envío hasta confirmación acumulativa (solo paquetes sin reenvío, últimas 512 muestras de cada intervalo de reporte). Incluye la espera hasta que la PS2 informa; no es el ping, ni la latencia de la imagen, ni un porcentaje de pérdida.
- `Iniciar.bat --video-queue-frames 8` prueba recuperar antes cuando se acumulan demasiados cuadros completos en el PC. El valor normal es 20; a 30 fps, 8 y 20 cuadros equivalen a unos 267 y 667 ms de contenido, no de latencia medida. Un límite bajo puede aumentar los reinicios y los congelamientos breves. No deja escapar cuadros P sin una referencia I nueva.
- `Iniciar.bat --audio-queue-frames 4` limita la cola de audio del PC a cuatro cuadros MP2 completos (96 ms de audio a 48 kHz), descarta los que ya lleven más de 96 ms esperando y conserva los recientes si se reinicia el vídeo, una vez enviado el encabezado del flujo. Es experimental: los descartes pueden oírse; no limita la latencia del televisor ni de la PS2. Usa `0` para el comportamiento previo (predeterminado).
- `Iniciar.bat --gop-seconds 1` permite comparar intervalos nominales de cuadro I. El valor predeterminado conserva 10 s. Un intervalo menor no arregla por sí solo el comportamiento de la cola y puede reducir la calidad o aumentar ráfagas.

## Cambios y comprobaciones

- Menú nuevo: carátula individual bajo demanda, lista de cinco filas o mosaico de seis entradas y hasta 24 juegos, prueba de TV, aviso de lanzamiento fallido y controles en español e inglés. El menú usa dos buffers de 32 bits en SD y 16 en HD. `preview/` en el paquete contiene aproximaciones en PC con los atlas reales y un catálogo de prueba.
- Vídeo SD: dos buffers de 32 bits y una cadena DMA por imagen. Luminancia puntual, crominancia bilineal sin cortes entre bandas. Corregida la predicción diagonal de color. La imagen sigue siendo MPEG-2 I/P 4:2:0, BT.709 de rango limitado.
- Red: se tolera el falso aviso de enlace caído si la pila funciona. Se validan los ACK, las peticiones y los datagramas. Los mensajes de la consola se guardan en `mass0:/link.txt`.
- Pruebas en PC: `python link/server/test_link.py`, `python link/tools/preview.py` y `python nuld-av/tools/test_picture.py -v` (con `STIM_TEST_QSV=1` incluye Intel). La vista previa requiere GCC y Pillow. El patrón móvil de 30 imágenes a 640×448 dio 39,16 dB de PSNR Y con Equilibrado frente a 30,37 dB con Clásico en la prueba de Quick Sync. Se compara contra una referencia spline, antes de la salida de TV.
- `python link/server/check.py --port 18199 --video` comprueba el protocolo con un servidor de prueba separado (`python link/server/link.py --client 127.0.0.1 --port 18199 --pad-port 18198`). Esta prueba captura el escritorio, reemplaza la transmisión del servidor de prueba y descarta los datos. Las pruebas en PC no miden retardo de extremo a extremo, cortes audibles ni calidad física de la TV.

## Compilar y empaquetar

Desde la raíz de las fuentes con PS2DEV, PS2SDK y los ports de libmad instalados:

```sh
bash build.sh
```

Salida: `dist/link.elf`. En Windows con MinGW, Git y Python:

```powershell
gcc -O2 -static -o nuld-av/tools/psvpack.exe nuld-av/tools/psvpack.c
python link/tools/preview.py
python package.py --cc gcc
```

`package.py` genera `dist/Stim-Link.zip` y adjunta `Fuentes.zip` con los archivos bajo control de Git. Desde Linux usa `python package.py` con MinGW x86-64 en PATH, o `python package.py --packer ruta/a/psvpack.exe` con un PE32+ x64 compilado desde el mismo código. Las vistas generadas son opcionales. Para empaquetar de nuevo desde el ZIP de fuentes, inicializa un repositorio local y añade sus archivos a Git antes de ejecutar `package.py`.

## Créditos y licencias

Stim Link deriva de [NULD Link](https://github.com/danielnuld/nuld-link/tree/48356a21aee2e937f9d90005229dcd4ea839dec7) de Daniel Noé (GPLv3, `link/LICENSE`) y [NULD AV](https://github.com/danielnuld/nuld-av/tree/37cec7bb3736365f58e4ac81c0212dc5b74c70e1) de Daniel Noé (MIT, `nuld-av/LICENSE`). Se mantienen sus avisos. `nuld-av/src/psvdec.c` y `mc.s` proceden de libmpeg de ps2sdk, © 2006–2007 Eugene Plotnikov, Academic Free License 2.0 (`nuld-av/LICENSE-AFL-2.0`). Tipos Archivo, IBM Plex Mono y Michroma, SIL OFL 1.1 (`link/tools/fonts`). Cambios de Stim Link: 18 de diciembre de 2026. La documentación y el sitio originales de `link/site` se conservan como referencia histórica.

Referencias técnicas: [modos y filtro de PS2SDK](https://github.com/ps2dev/ps2sdk/blob/master/ee/graph/src/graph_mode.c), [reservas de VRAM](https://github.com/ps2dev/ps2sdk/blob/master/ee/graph/src/graph_vram.c), [escalador FFmpeg](https://ffmpeg.org/ffmpeg-scaler.html) y [filtros de vídeo](https://ffmpeg.org/ffmpeg-filters.html).
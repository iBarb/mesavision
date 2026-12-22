# MesaVision: monitoreo inteligente de mesas de restaurante

Una cámara mira el salón y, para cada mesa, MesaVision indica:
- si llegaron clientes y **cuánto tiempo llevan esperando**, con color amarillo, naranja o rojo según la espera;
- si un cliente **levanta la mano** para llamar al mozo;
- si la mesa lleva **mucho tiempo sin atención**;
- si la mesa **necesita limpieza**, cuando los clientes se fueron y quedaron vasos, platos o botellas.

Usa YOLOv8-pose para las personas, la mano levantada y para saber quién está **sentado** (solo los sentados cuentan como clientes), y YOLOv8 para los objetos. Reconoce al mozo por el color de su uniforme y lleva una máquina de estados por mesa. Cada visita (mesa, clientes, tiempo en la mesa, espera hasta la primera atención) queda guardada en una base de datos SQLite.

## Colores
| Color | Estado |
|---|---|
| 🟢 Verde | Libre |
| 🟡 Amarillo, 🟠 naranja, 🔴 rojo | Clientes esperando la primera atención (según el tiempo) |
| 🔵 Azul | Atendida (ya pasó el mozo) |
| 🔴 Rojo parpadeante | Un cliente levantó la mano |
| 🟠 Naranja | Mucho tiempo sin que pase el mozo |
| 🟣 Morado | Por limpiar |

## Instalación (una sola vez)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Uso
1. **Marcar las mesas** sobre la imagen de la cámara. Con clics dibujas el contorno de cada mesa con sus sillas; `n` pasa a la siguiente mesa y `s` guarda.
   ```powershell
   .\.venv\Scripts\python.exe definir_mesas.py --fuente 0 --salida mesas_webcam.json
   ```
2. **Iniciar la detección**, que abre una ventana con el video y las mesas coloreadas:
   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```
   Teclas: `q` salir · `r` reiniciar las mesas · `f` pantalla completa.
3. **Abrir el panel web**, en otra terminal:
   ```powershell
   .\.venv\Scripts\streamlit.exe run dashboard.py
   ```
También puedes hacer doble clic en `iniciar_demo.bat`, que abre el detector y el panel a la vez.

## Panel web con video en vivo (FastAPI)
`servidor.py` hace lo mismo que `main.py`, pero muestra todo en el navegador, en **http://localhost:8000**:
- el **video en vivo** con las mesas coloreadas;
- tarjetas con **ocupación, clientes sentados, mesas libres, por limpiar, espera más larga y alertas**;
- un **plano de mesas** con el estado, el tiempo y un punto por cada cliente;
- el **historial** guardado en `data/historial.db` (SQLite): visitas de hoy, visitas por hora, resumen por mesa y últimos eventos;
- **Ajustes** (botón arriba a la derecha): modo demo, ignorar personas de pie, contar como mozo a quien está de pie, sonido y reiniciar mesas.

```powershell
.\.venv\Scripts\python.exe servidor.py --fuente videos\cctv_restaurante.mp4 --mesas mesas_cctv.json
```
O doble clic en `iniciar_web.bat` (usa la webcam de `config.yaml`). Con un video, el servidor lo repite al terminar (`--una-vez` para no repetirlo). Para verlo desde un celular en la misma red Wi-Fi agrega `--red` y abre la dirección que aparece en la terminal.

**Enlace público (Tailscale Funnel):** abre sin contraseña y es solo para ver: no muestra los controles y el servidor rechaza cualquier cambio (`mesavision/acceso.py`). Los ajustes, la pausa y reiniciar mesas funcionan desde esta PC, en `localhost:8000`.

**Transmisión en vivo o cámara IP:** `--fuente` acepta un enlace de YouTube (necesita `yt-dlp`) o una cámara `rtsp://...`; si la conexión se corta, se reconecta sola. `--recorte x,y,ancho,alto` usa solo una parte de la imagen (para quitar logos o la fecha) y `--tamano-imagen 1280` ayuda cuando las personas se ven pequeñas o hay poca luz. Ejemplo con la cámara del restaurante El Dorado (Puerto Vallarta):
```powershell
.\.venv\Scripts\python.exe servidor.py --fuente "https://www.youtube.com/watch?v=9P2yrNh0oJ4" --recorte 0,180,1280,540 --mesas mesas_eldorado.json --sin-demo --tamano-imagen 1280 --confianza 0.35
```

**Retroceder:** con un video grabado, debajo del video hay pausa, ±10 s, una barra de tiempo y velocidad (0.5x a 8x). En vivo también se puede retroceder: el panel guarda los últimos `web.diferido_minutos` (30) en `data/diferido`, sigue analizando el directo mientras tanto y el botón **● En vivo** vuelve al directo. Al retroceder, las tarjetas y el plano muestran cómo estaba el salón en ese momento.

**Mano levantada:** para evitar falsos positivos (tomar un trago, tocarse la cabeza, gesticular), cuenta solo si el codo está por encima del hombro y la muñeca claramente por encima de la cabeza, como al levantar la mano en clase.

`mesas_cctv.json` ya tiene marcadas las 6 mesas del video de prueba `videos/cctv_restaurante.mp4` (cámara de seguridad de un restaurante, 43 s, del curso gratuito de CVZone).

**Con un video en vez de la webcam:**
```powershell
.\.venv\Scripts\python.exe definir_mesas.py --fuente videos\restaurante.mp4 --salida mesas_video.json --segundo 5
.\.venv\Scripts\python.exe main.py --fuente videos\restaurante.mp4 --mesas mesas_video.json --repetir
```
Para grabar el resultado (sirve para el paper o como respaldo) agrega `--grabar salida.mp4`.

## Guion de la demo (modo demo: los minutos pasan a segundos)
1. La mesa vacía aparece en **verde**.
2. Dos integrantes se sientan. A los 2 s la mesa pasa a **amarillo**, a los 15 s a **naranja** y a los 30 s a **rojo**, y suena una alerta.
3. Llega el "mozo" con un **chaleco amarillo o verde fosforescente**. La mesa pasa a **azul**.
4. Un cliente **levanta la mano**: la mesa **parpadea en rojo** y suena una alerta. Vuelve el mozo y la mesa regresa a azul.
5. Esperan 40 s sin que pase el mozo: la mesa pasa a **naranja** por falta de atención.
6. Se van y dejan una **botella o un vaso** sobre la mesa: **morado**, por limpiar.
7. Se retira la botella: la mesa vuelve a **verde**.
8. El panel web muestra los indicadores: espera promedio, tiempo de respuesta, ocupación y limpieza.

## Configuración (`config.yaml`)
- `modo_demo`: activa los tiempos cortos para la exposición. Ponlo en `false` para un restaurante real (3, 6 y 10 minutos).
- `mozo.hsv_min` y `mozo.hsv_max`: el rango de color del uniforme del mozo. Por defecto es el amarillo o verde fosforescente de un chaleco de seguridad.
- `mozo.de_pie_es_mozo` (activado): para meseros sin chaleco de color. Una persona de pie dentro o al costado de una mesa con clientes cuenta como visita del mozo si se queda ahí `visita_mozo` segundos. `mozo.margen_mesa` dice qué tan cerca cuenta (0.25 = una cuarta parte del tamaño de la mesa). Desventaja: un amigo que llega de pie a una mesa ya ocupada también cuenta como visita.
- `personas.filtro_de_pie`: solo cuentan como clientes las personas sentadas. Así un mesero o alguien que pasa junto a la mesa no la marca como ocupada.
- Objetos fijos: cuando una mesa está libre y no hay nadie junto a ella, lo que el detector ve encima (servilletero, cartel, salero) se aprende como parte de la mesa y no la marca "Por limpiar". Solo cuenta lo que queda después de una visita. Si al arrancar alguna mesa tiene platos sucios, retíralos y presiona `r` (o "Reiniciar mesas" en el panel) para que vuelva a aprender.
- `tiempos.ventana_conteo`: segundos que se usan para fijar cuántos clientes hay en cada mesa (evita que el número salte de un cuadro a otro).
- `web.puerto`: puerto del panel web (8000).
- `alertas.telegram_token` y `alertas.telegram_chat_id`: si los llenas, las alertas también llegan a Telegram.

## Pruebas
```powershell
.\.venv\Scripts\python.exe -m tests.test_estados
```
Simula el ciclo completo de una mesa sin usar la cámara.
```powershell
.\.venv\Scripts\python.exe -m tests.test_panel
```
Prueba el filtro de pie/sentado, el conteo estable de clientes y el historial SQLite.

## Archivos
| Archivo | Qué hace |
|---|---|
| `main.py` | Abre el motor en una ventana de OpenCV |
| `servidor.py` | Abre el motor con el panel web (FastAPI): video en vivo, API y ajustes |
| `web/index.html` | Página del panel web: tarjetas, video, plano de mesas e historial |
| `mesavision/motor.py` | Bucle principal: captura, detección, reglas, estados, dibujo e historial |
| `mesavision/historial.py` | Base de datos SQLite con las visitas y los eventos (`data/historial.db`) |
| `definir_mesas.py` | Herramienta para marcar las mesas con el mouse |
| `dashboard.py` | Panel web en Streamlit |
| `mesavision/detector.py` | Modelos YOLOv8 y YOLOv8-pose en la GPU |
| `mesavision/reglas.py` | Asigna personas y objetos a cada mesa, distingue sentado/de pie, detecta la mano levantada y al mozo |
| `mesavision/estado_mesas.py` | Máquina de estados con temporizadores, filtro anti-parpadeo, conteo estable y datos de cada visita |
| `mesavision/dibujo.py` | Dibujo de las mesas, los temporizadores y las alertas |
| `mesavision/eventos.py` | Registro de eventos (`data/eventos.csv`) y estado para el panel (`data/estado.json`) |
| `mesavision/alertas.py` | Alertas por sonido y Telegram |

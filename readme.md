# JARVIS + Claude

Asistente de voz para Windows con un holograma flotante, que usa **Claude** como cerebro.
Le hablas, te contesta con voz, ve tu pantalla, controla la PC, aprende de ti
y le pasa las preguntas y los trabajos difíciles a Claude.

Está basado en **[Mark LVII de FatihMakes](https://github.com/FatihMakes/Mark-LVII)**
(licencia CC BY-NC 4.0). Las diferencias con el original se explican más abajo.

## Qué hace

- **Voz en tiempo real** con Gemini Live (clave gratis), en español.
- **Claude es el cerebro**: las preguntas, investigaciones, tareas, cálculos, código y
  textos se los manda a Claude Code. Claude recuerda la conversación
  entre pedidos y usa tus skills y conectores.
- **"Escríbele a Claude…"**: abre la app de escritorio de Claude, escribe el mensaje
  y lo envía solo.
- **Holograma flotante**: un núcleo animado y transparente que reacciona cuando hablas,
  piensas o habla JARVIS. Lo puedes arrastrar a cualquier lado y cambiarle el tamaño con la rueda del mouse.
- **Panel holográfico** (con doble clic en el holograma o desde la barra
  de tareas): memoria, herramientas, CPU/RAM/batería, lo que ve en pantalla y una caja de texto.
- **Di "detente"** (o "stop", "cállate", "silencio", "basta") mientras habla y se calla
  al instante. Lo reconoce sin internet, con Vosk.
- **Anti-eco**: cuando le hablas encima, JARVIS baja su volumen al 20 % para oírte, y
  su propio eco nunca puede detenerlo. Con audífonos funciona todavía mejor.
- **Ve tu pantalla** cada pocos segundos, para saber en qué estás.
- **Aprende**: guarda solo lo que le cuentas, y Claude también puede guardar datos en su memoria.
- **Control por gestos** con la cámara: mover el mouse, clic, scroll, volumen y pausa.
- **Actúa sin preguntar** las cosas normales. Solo pide confirmación antes de borrar,
  enviar mensajes a otras personas, comprar o apagar.

## Instalación (Windows 10/11)

```powershell
git clone https://github.com/dgutierrez2005-dotcom/jarvis-claude.git
cd jarvis-claude
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Después hay dos pasos que solo puedes hacer tú:

1. `claude auth login` y entrar con tu cuenta de Claude (Pro/Max).
2. Abrir **JARVIS** desde el Escritorio y pegar tu clave gratis de Gemini, que se saca en
   https://aistudio.google.com/apikey.

Opcional: instala la [app de escritorio de Claude](https://claude.ai/download) para usar
"escríbele a Claude".

## Claude como JARVIS (modo cerebro)

En este modo Claude toma todas las decisiones. JARVIS solo escucha, muestra el holograma
y lee las respuestas en voz alta. Cada cosa que dices llega como mensaje `[JARVIS voz] …`
a una sesión fija llamada **JARVIS** en la app de escritorio de Claude. Ahí Claude actúa con
todas sus herramientas: tu pantalla, el mouse, el navegador, los archivos y los conectores.
Puedes leer toda la conversación en la app o en el celular con Control remoto.

Para activarlo:

1. Crea la carpeta `cerebro` al lado de la carpeta del programa y copia dentro
   [docs/cerebro-CLAUDE.md](docs/cerebro-CLAUDE.md) con el nombre `CLAUDE.md`.
2. En la app de Claude (pestaña Code), abre una sesión nueva en la carpeta `cerebro`
   y llámala JARVIS.
3. Copia el enlace de la sesión (`claude://claude.ai/epitaxy/local_…`) y ponlo en
   `config/api_keys.json` como `"brain_session_link"`.

Si el plugin `claude_brain` está activo, JARVIS entra en modo cerebro y solo le deja a la voz
la herramienta que le pasa los pedidos a Claude. Los permisos que pide Claude los
apruebas tú en la app.

## Cómo se usa

| Dices | Qué pasa |
|---|---|
| "¿Cómo calculo un eje por deflexión?" | Se lo pasa a Claude y te lee la respuesta |
| "Escríbele a Claude: revisa mi código" | Lo escribe y lo envía en la app de Claude |
| "Detente" | Se calla al instante |
| "Abre SolidWorks" | Abre el programa |
| "¿Qué tengo en pantalla?" | Lo describe |
| "Recuerda que mi parcial es el viernes" | Lo guarda en su memoria |
| "Activa el control por gestos" | Abre la cámara para manejar la PC con la mano |
| "Deja de ver mi pantalla" | Apaga la visión continua |

Sobre el holograma: **arrastrar** lo mueve, la **rueda** cambia el tamaño, el **doble clic** abre el panel
y el **clic derecho** abre un menú con el panel, la ventana clásica, los subtítulos y Apagar.

## Seguridad y privacidad

- La clave de Gemini (`config/api_keys.json`) y tu memoria (`memory/long_term.json`) se
  quedan en tu PC: están en `.gitignore`.
- El panel web solo escucha en `127.0.0.1` y usa una clave secreta nueva en cada arranque.
  Ninguna página web abierta puede leerlo ni mandarle órdenes.
- Desde JARVIS, Claude solo puede usar herramientas de lectura (buscar en la web y leer archivos).
  Para escribir, borrar o ejecutar comandos tienes que aprobarlo tú en Claude.
- JARVIS nunca pulsa los botones de permiso de Claude por ti.

## Cambios respecto a Mark LVII

Archivos nuevos:

- `plugins/ask_claude.py`: Claude Code como cerebro, con memoria compartida y `--continue`.
- `plugins/claude_app.py`: escribe y envía mensajes en la app de escritorio de Claude.
- `plugins/screen_watch.py` y `core/screen_watch.py`: ve la pantalla de forma continua.
- `plugins/gesture_control.py`: control por gestos con MediaPipe.
- `core/stop_word.py`: "detente" por voz, con Vosk y sin internet.
- `core/holo_bridge.py` y `web/jarvis-hud.html`: el panel holográfico en vivo.
- `gui/holo_orb.py`: el holograma flotante.

Archivos modificados:

- `main.py`: conexiones con todo lo anterior.
- `core/prompt.txt`: Claude como cerebro, aprender siempre, actuar sin preguntar.
- `.gitignore`: arreglado. En el original, los comentarios al final de cada línea
  hacían que git no ignorara `config/api_keys.json`.

El README original está en [docs/MARK-LVII-ORIGINAL.md](docs/MARK-LVII-ORIGINAL.md).

## Licencia

**CC BY-NC 4.0**, igual que el original. Puedes usarlo, modificarlo y compartirlo citando
a FatihMakes y a este repositorio. **No se permite el uso comercial.** Ver [LICENSE](LICENSE).

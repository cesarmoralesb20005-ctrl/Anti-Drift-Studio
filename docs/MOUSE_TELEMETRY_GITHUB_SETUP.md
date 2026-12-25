# Telemetría anónima de hardware hacia GitHub (Opt-In)

Anti-Drift Studio incluye una opción **desactivada por defecto** para que los usuarios que lo activen puedan compartir la huella HID anónima de su ratón y ayudar a agregar soporte nativo seguro.

## Qué datos se envían (y qué NO se envía)

- **Sí se incluye:**
  - `VID:PID`, nombre USB genérico sanitizado (`hid_name`), `usagePage:usage`, `Report IDs` y `report_descriptor` en hexadecimal.
  - Clasificación en Anti-Drift (`unsupported_mouse`, `compatible_mouse`, `compatible_dongle`, `bootloader_blocked`).
  - Solo en dispositivos ya verificados (`x8se`, `atk_compx`, `atk_bitmouse`), lectura pasiva `CID,MID` y versión de firmware.
- **Nunca se lee ni se envía:**
  - Números de serie (`HID_UNIQ`), rutas físicas (`HID_PHYS`, `/dev/hidraw*`), usuario, hostname, rutas locales ni dirección IP.

## Modo Híbrido (cómo llega a GitHub)

1. **Con Relay HTTPS (100% silencioso, sin cuenta de GitHub ni abrir navegador):**
   Anti-Drift envía el JSON por `POST` a un Cloudflare Worker tuyo que crea (y deduplica por firma `VID:PID:hash`) un Issue con etiqueta `mouse-telemetry` en `cesarmoralesb20005-ctrl/Anti-Drift-Studio`.
2. **Respaldo sin servidor (Issue pre-llenado en GitHub):**
   Si aún no despliegas el Worker, el botón **"Enviar diagnóstico"** en la UI genera y abre el formulario `issues/new` en GitHub con título y JSON ya pegados.

---

## Cómo desplegar el Cloudflare Worker gratuito (3 minutos)

1. Crea un **Fine-grained Personal Access Token** en GitHub:
   - Repository access: **Only select repositories** → `cesarmoralesb20005-ctrl/Anti-Drift-Studio`
   - Permissions → **Issues: Read and write** (ningún otro permiso necesario).
2. En **Cloudflare Dashboard → Workers & Pages → Create Worker**:
   - Pega el contenido de `scripts/github_mouse_telemetry_worker.js` y despliega.
   - En **Settings → Variables and Secrets**, agrega un Secret llamado `GITHUB_TOKEN` con tu token del paso 1.
   - En tu repo de GitHub, asegúrate de crear la etiqueta `mouse-telemetry` (o el Worker igual creará el issue).
3. Copia la URL `https://tu-worker.workers.dev` y pégala en:
   - `antidrift/mouse/telemetry.py` → constante `DEFAULT_TELEMETRY_RELAY_URL`, **o**
   - Desde la ventana de **Telemetría Anónima** dentro de Anti-Drift Studio (o variable `ANTIDRIFT_TELEMETRY_RELAY_URL`).

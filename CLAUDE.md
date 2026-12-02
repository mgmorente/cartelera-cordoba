# Cartelera de los teatros de Córdoba

Proyecto personal (no es de PACC). Web pública, no oficial, con lo que hay a la venta en el Gran Teatro, el Teatro Góngora, el Teatro de la Axerquía y el Teatro Avanti. Responder en español.

- Web: https://mgmorente.github.io/cartelera-cordoba/ (GitHub Pages sirve `index.html` de la rama `main`).
- Repositorio público: no subir datos personales ni direcciones de correo. Los commits usan el correo `noreply` de GitHub (ya configurado en este repo).

## Cómo funciona

- `actualizar.py` (solo biblioteca estándar) lee las fuentes y regenera `index.html` a partir de `plantillas/pagina.html`. Con `--publicar` hace commit y push.
- `index.html` es un fichero generado: **no editarlo a mano**. El diseño se cambia en `plantillas/pagina.html` y los textos de cada obra en `datos/fichas.json`.
- Fuentes:
  - Gran Teatro y Góngora: venta de convenios Janto (`conveniosteatrocordoba.janto.es`) para fechas, precios por zona y entradas libres. La ficha oficial (`teatrocordoba.es`) solo se consulta para obras sin ficha.
  - Teatro Avanti: `teatroavanti.com` (ids con prefijo `av`). No publica entradas libres ni reparto; a veces enlaza la compra de otro evento, por eso se valida el enlace de Entradium contra el título.
  - Teatro de la Axerquía: página de la sala en `teatrocordoba.es/teatro/teatro-de-la-axerquia/` (ids con prefijo `ax-` + slug). No está en la venta de convenios: sus espectáculos son de promotores externos, sin entradas libres ni descuento de convenio. Es sala de verano, puede no tener nada anunciado.
- `datos/fichas.json`: argumento, reparto, género y público de cada obra, **redactados con palabras propias** (no copiar las sinopsis de los teatros). Clave = id del evento.
- Ficheros locales que no se suben (`.gitignore`): `estado.json` (obras ya vistas), `novedades.json` (última ejecución), `pendientes.json` (obras sin ficha, con el texto del teatro para resumirlo), `avisos_pendientes.json` (cola del correo), `avanti_cache.json`, `axerquia_cache.json`, `registro.log`.

## Automatización

- Tarea de Windows «Cartelera Cordoba», miércoles 09:30: ejecuta `tarea.ps1` (actualiza, publica y muestra una notificación si hay obras nuevas o si falla). `tarea.ps1` va solo en ASCII.
- Tarea programada de Claude `aviso-cartelera-cordoba`, miércoles sobre las 10:15: si `datos/avisos_pendientes.json` tiene algo, envía un correo con el conector de Microsoft 365 y vacía la cola. No usar el Outlook de escritorio (no tiene cuenta configurada).

## Tareas habituales

- «Redacta las fichas nuevas»: leer `datos/pendientes.json`, escribir la ficha de cada obra en `datos/fichas.json` (mismos campos que las existentes) y ejecutar `python actualizar.py --publicar`.
- Añadir otro teatro: escribir su lector al estilo de `lee_avanti()` o `lee_axerquia()` (devuelve sesiones y un bloque `auto` con los datos básicos), darle un prefijo de id en `EXTERNAS`, añadir la sala a `SALA` y el lector al bucle de `main()`.
- Géneros en uso: Drama, Comedia, Clásicos, Lírica y zarzuela, Música, Familiar, Circo, Danza, Humor y monólogos.

## Decisiones tomadas

- Página «no oficial» y con `noindex`, para que no se confunda con las webs de los teatros.
- Las fotos se enlazan desde las webs de los teatros; no se copian al repositorio.
- El precio «con convenio» aplica el descuento máximo (50 %); hay colectivos al 30 % y al 20 %.
- Una obra nueva luce la etiqueta «Nuevo» 14 días y sale sin resumen hasta que se redacta su ficha.

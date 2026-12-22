# 🧠 Notas — PWA + app Android

Aplicación de notas **Org-Roam** con cliente web/PWA y app Android,
sincronizada con repositorios de GitHub. Este README resume todo el
sistema: arquitectura, funciones, despliegue y actualizaciones. El detalle
de la app está en [`android/README.md`](android/README.md).

Estado a 22 de diciembre de 2026.

## Qué es

Sistema personal/familiar de notas **Org-Roam** con dos clientes sobre el
mismo servidor:

- **Web/PWA** en `https://notas.tejelonsos.es`: visualizar, navegar,
  editar, crear y borrar notas, grafo de enlaces, captura rápida al
  compartir. Instalable como PWA.
- **App Android** (`es.tejelonsos.notas`): envoltorio WebView con
  desbloqueo por huella que evita teclear la contraseña del proxy en cada
  apertura, recibe texto compartido y se **autoactualiza** desde el propio
  servidor.

Las notas viven en repositorios de **GitHub** (uno por usuario); el servidor
las sincroniza y cachea en SQLite. Guardar una nota genera commit vía API
de GitHub, sin cliente git local.

## Arquitectura

```
Navegador / PWA ──┐
                  ├──> Nginx Proxy Manager ──> contenedor notas (FastAPI :8000)
App Android ──────┘    Basic Auth multiusuario     │  SQLite (data/notas.db)
                       X-Remote-User                └──> GitHub API (notas .org)
```

- **Servidor**: FastAPI + Jinja2 (HTML renderizado en servidor), Uvicorn,
  SQLite. Código en `app/` (`main.py`, `database.py`, `github_client.py`,
  `org_parser.py`, `sync_manager.py`, `templates/`, `static/`).
- **Contenedor**: Docker Compose, red externa `proxy`, sin puerto
  publicado; `./data` → `/app/data` y `./app` → `/app` (el código se monta,
  así que desplegar un cambio de código es copiar el fichero y reiniciar).
- **Autenticación**: la app no tiene login propio. Nginx Proxy Manager
  protege el host con HTTP Basic Auth (lista de acceso `family`,
  multiusuario) y pasa el usuario en `X-Remote-User`; cada usuario tiene
  su configuración, sus notas y su token de GitHub. Sin cabecera se usa
  `DEFAULT_USER`.
- **Excepciones al Basic Auth** en NPM (para que la PWA instale y la app
  se actualice sin credenciales): `/manifest.json`, `/sw.js`,
  `/favicon.ico`, `/static/` y `/android/`. El resto devuelve 401 sin
  autenticar.

## Funciones de la web/PWA

- **Árbol de notas** (`/tree`) navegable por enlaces Org-Roam, con
  huérfanas y jerarquía; lista completa en `/notes` (`/list`).
- **Lectura** (`/notes/<ruta>`, `/notes/id/<uuid>`): renderizado Org
  (encabezados, listas, tareas `[ ]`/`[X]`, bloques `#+BEGIN_SRC`, citas,
  tablas), enlaces internos `[[id:UUID][Título]]` navegables y panel de
  **backlinks**.
- **Editor** (`/edit/<ruta>`): barra de herramientas Org, selector de
  enlaces con buscador, atajos (Tab, Ctrl/Cmd+S). Antes de editar fuerza
  sincronización para trabajar sobre la última versión remota.
- **Nueva nota** (`/new`): genera cabecera Org-Roam (`:ID:` UUID v4,
  `#+filetags:`, `#+date:`).
- **Borrar** (`/delete/<ruta>`) y **sincronizar** (`/sync`) con GitHub.
- **Grafo** (`/graph` + `/api/graph-data`): red de notas con vis-network,
  filtro por etiquetas y búsqueda.
- **APIs JSON**: `/api/notes-search`, `/api/tree-node`,
  `/api/tree-orphans`, `/api/tree-hierarchy`, `/api/graph-data`,
  `/api/test-connection`.
- **Captura rápida** (`/share-target`, `/api/quick-capture`): recibe
  título/texto/URL (share target de la PWA o de la app Android) y añade la
  entrada a la nota `borrador`. Un enlace se guarda como
  `[[url][título]]`, sin duplicar la URL fuera de los corchetes.
- **Ajustes** (`/settings`): repositorio, rama, ruta de notas y token de
  GitHub por usuario (guardado en SQLite, nunca en el repo).
- **PWA**: manifest, service worker e iconos; menú desplegable con
  «Instalar App» y «📱 App Android» (descarga del APK desde
  `/android/notas.apk`).
- **Endpoints de actualización Android**: `GET /android/version.json` y
  `GET /android/notas.apk`, servidos desde `data/android/` sin reiniciar
  el contenedor al sustituir los ficheros.

## App Android

Kotlin sin AndroidX, minSdk 30 (Android 11+), targetSdk 35, paquete
`es.tejelonsos.notas`. Código en `android/`.

- **Problema que resuelve**: Android no persiste las credenciales Basic
  Auth de una PWA instalada y pide la contraseña en cada apertura.
- **Primera ejecución**: URL (por defecto `https://notas.tejelonsos.es`),
  usuario y contraseña. Se guardan cifrados con **AES-256-GCM** y clave
  de **Android Keystore** que exige autenticación biométrica fuerte (o
  PIN/patrón) en cada uso y se invalida al registrar una huella nueva.
- **Uso diario**: abrir → huella → dentro. La app responde al Basic Auth
  solo para el host configurado y por HTTPS; si el servidor rechaza las
  credenciales no entra en bucle y muestra los ajustes.
- **Interfaz**: WebView a pantalla completa (insets de barra de estado,
  navegación y teclado respetados), sin barra nativa duplicada; botón
  flotante discreto «⋯» con Recargar, Ajustes de la app y Buscar
  actualización. Botón atrás con historial del WebView, enlaces externos
  al navegador, descargas con `DownloadManager` y selector de ficheros
  para subidas.
- **Compartir**: aparece en el menú Compartir de Android (`ACTION_SEND`
  texto); extrae la primera URL como enlace, retira esa URL del texto y lo
  envía a `/share-target`.
- **Autoactualización**: tras desbloquear comprueba
  `/android/version.json` (también sin credenciales en la primera
  configuración); si hay versión nueva avisa con las novedades, descarga
  el APK con progreso, verifica su **SHA-256** e instala con
  `PackageInstaller` conservando datos y credenciales. Android pide una
  confirmación por actualización y, la primera vez, el permiso de
  instalar aplicaciones desconocidas para Notas.
- **Seguridad**: `allowBackup=false`, solo HTTPS, contenido mixto
  prohibido, acceso a ficheros del WebView desactivado; en
  `SharedPreferences` solo quedan URL, IV y texto cifrado.

### Historial de versiones de la app

| Versión | Novedad |
|---------|---------|
| 1.0 | Primera versión: WebView, huella, credenciales cifradas |
| 1.1 | Descarga desde el menú web y autoactualización |
| 1.2 | Campos de usuario/URL utilizables, contraseña enmascarada, actualización sin credenciales |
| 1.3 | Corrección del error de clave segura (`timeout` Keystore) |
| 1.4 | Insets del sistema: la barra ya no se solapa con la de estado |
| 1.5 | Sin barra nativa: pantalla completa y botón flotante de menú |
| 1.6 | Al compartir, la URL ya no se guarda duplicada |

## Despliegue y publicación de actualizaciones

- **Servidor** (VPS, `~/docker/notas`): copiar los ficheros cambiados de
  `app/` (con copia de seguridad previa) y `docker restart notas`. Los
  datos (`data/notas.db`, `data/android/`) no están en el repo.
- **Nueva versión de la app**: compilar firmado **con la misma clave de
  siempre**, subir el APK a `data/android/notas.apk` en el VPS y
  reescribir `data/android/version.json` con `versionCode`,
  `versionName`, `sha256` y `notes`. No hace falta reiniciar el
  contenedor. Las apps instaladas se actualizan solas al abrirse.
- **CI**: `.github/workflows/build.yml` compila `android/` con JDK 17 y
  Gradle 8.9 en cada push que toque la app. Firma release solo si existen
  los secrets `KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`, `KEY_ALIAS` y
  `KEY_PASSWORD`; si no, compila debug (no instalable sobre la release).
- **Clave de firma**: el keystore y su contraseña nunca van al repo.
  Sin esa clave no se pueden publicar actualizaciones que Android acepte
  sobre la app ya instalada: hay que guardar una copia de seguridad.

## Repositorio

Monorepo público `sherlockes/notas`: servidor en la raíz (un clon
despliega igual con Docker Compose), app en `android/`, workflow en
`.github/workflows/`. `.env` y `data/` están fuera del repo; no hay
secretos en el código.

## Pendiente / ideas

- Copia de seguridad del keystore de firma fuera de la máquina de
  compilación y, opcionalmente, secrets de firma en GitHub Actions.
- Rediseño nativo completo valorado y aplazado: exigiría API de
  lectura/escritura de notas y renderizado Org nativo; de momento el
  envoltorio cubre el uso diario. Vía intermedia posible: navegación y
  búsqueda nativas (ya hay APIs JSON) con lectura/edición en WebView.

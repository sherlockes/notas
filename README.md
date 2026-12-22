# 🧠 Notas Org-Roam Web

Aplicación web contenerizada para visualizar, enlazar, editar y gestionar notas en formato **Org-Roam** sincronizadas directamente con repositorios de GitHub.

📋 **Resumen completo del sistema (PWA + app Android, despliegue y actualizaciones): [`RESUMEN.md`](RESUMEN.md)**

---

## 🌟 Características

1. **🔒 Autenticación Multi-Usuario por Proxy**:
   - Integrada con el Proxy Inverso (Nginx Proxy Manager) y la lista de acceso `family`.
   - Cada usuario (`sherlockes`, `sara`, etc.) tiene su propia configuración independiente, sus propias notas y su propio token de GitHub.
   
2. **🔄 Sincronización Bidireccional con GitHub**:
   - Descarga el árbol de notas y almacena en caché local SQLite solo los archivos modificados basándose en SHAs.
   - Guardar una nota genera automáticamente un commit y push directo en GitHub vía API REST sin necesidad de cliente git local.
   
3. **📝 Renderizado Org-Roam y Enlaces Bidireccionales (Backlinks)**:
   - Soporte para sintaxis Org-mode: encabezados, listas, tareas con checkboxes `[ ]`/`[X]`, bloques de código `#+BEGIN_SRC`, citas y tablas.
   - Enlaces internos Org-Roam `[[id:UUID][Título]]` navegables con un solo clic.
   - Panel de **Backlinks**: muestra todas las notas que enlazan a la nota actual.
   
4. **✏️ Editor con Barra de Herramientas Org**:
   - Formato rápido (negrita, cursiva, código, encabezados, bloques de código, tareas).
   - Selector inteligente de enlaces: buscador modal para insertar `[[id:UUID][Título]]` de cualquier otra nota existente.
   - Atajos de teclado (Tab para indentar, `Ctrl+S` / `Cmd+S` para guardar en GitHub).
   
5. **➕ Creación de Notas compatibles con Org-Roam**:
   - Generación automática de encabezado `:PROPERTIES:\n:ID: ...\n:END:` con UUID v4 único.
   - Etiquetas `#+filetags:` y fecha `#+date:`.
   
6. **🕸️ Grafo Interactivo de Conexiones**:
   - Visualización de la red de notas y enlaces mediante `vis-network`.
   - Filtrado por etiquetas y búsqueda dinámica.

---

## 🌐 Despliegue en Docker

- **Subdominio**: `https://notas.tejelonsos.es`
- **Lista de Acceso**: `family` (Nginx Proxy Manager)
- **Red Interna**: `proxy` (puerto interno 8000)
- **Persistencia**: `./data` montado en `/app/data` (base de datos SQLite `notas.db`)

---

## 📱 App Android

En [`android/`](android/) está la app Android envoltorio (Kotlin, WebView): se configura una vez con URL, usuario y contraseña, guarda las credenciales cifradas con Android Keystore tras desbloqueo biométrico y responde automáticamente al Basic Auth de Nginx Proxy Manager, sin teclear la contraseña en cada apertura como ocurre con la PWA. El workflow `.github/workflows/build.yml` compila el APK en GitHub Actions. Detalles en [`android/README.md`](android/README.md).

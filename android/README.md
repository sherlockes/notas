# Notas — app Android

App Android envoltorio para el servicio web de notas (Org-Roam) que vive en la
raíz de este monorepo (`sherlockes/notas`). El código de la app está en la
carpeta `android/`; el workflow de compilación, en `.github/workflows/build.yml`
de la raíz.

La web está protegida por Nginx Proxy Manager con HTTP Basic Auth multiusuario.
En la PWA instalada, Android no persiste esas credenciales y pide la contraseña
en cada apertura. Esta app lo resuelve sin tocar el servidor:

1. **Primera ejecución:** introduces URL (por defecto
   `https://notas.tejelonsos.es`), usuario y contraseña.
2. Las credenciales se guardan **cifradas** y solo se descifran tras desbloquear
   con **huella** (o el PIN/patrón del dispositivo).
3. La app carga la web en un WebView y responde automáticamente al Basic Auth,
   solo para el host configurado y por HTTPS.

Cada persona instala el APK y configura su propio usuario, así que el
multiusuario se mantiene intacto.

## Funciones

- Desbloqueo biométrico nativo (`BiometricPrompt` + `CryptoObject`), sin AndroidX.
- Barra superior con recargar y ajustes; desde ajustes puedes cambiar
  URL/usuario/contraseña o borrar las credenciales.
- Recibe texto compartido desde otras apps y lo envía a `/share-target`.
- Enlaces externos se abren en el navegador; la navegación interna se limita
  al host configurado.
- Descargas con `DownloadManager` (con cabecera `Authorization` solo para el
  host configurado) y selector de ficheros para subidas.
- Botón atrás con el historial del WebView.

## Seguridad

- Usuario y contraseña se cifran con **AES-256-GCM** usando una clave de
  **Android Keystore** con `setUserAuthenticationRequired(true)`: la clave solo
  se puede usar tras autenticación biométrica fuerte o credencial del
  dispositivo, en cada uso.
- La clave se **invalida al registrar una huella nueva**
  (`setInvalidatedByBiometricEnrollment(true)`); en ese caso la app pide
  reconfigurar las credenciales.
- En `SharedPreferences` solo quedan la URL, el IV y el texto cifrado.
  `allowBackup=false`, sin tráfico en claro (solo HTTPS), contenido mixto
  prohibido y acceso a ficheros del WebView desactivado.
- Las credenciales solo se envían al host configurado por HTTPS. Si el servidor
  las rechaza (segundo 401 para la misma URL), la app no entra en bucle: cancela
  y muestra los ajustes con un aviso.

Requisito: Android 11 (API 30) o superior, con huella o PIN/patrón configurado.

## Compilar

Requiere JDK 17, Android SDK (platform 35, build-tools 35) y Gradle 8.9.
No hay gradle wrapper en el repo; se usa el Gradle instalado:

```bash
cd android
gradle assembleDebug        # APK debug
gradle assembleRelease      # APK release (firmado si hay variables de firma)
```

La firma release se lee de variables de entorno; si falta alguna, el build
release queda sin firmar:

| Variable            | Contenido                          |
|---------------------|------------------------------------|
| `KEYSTORE_FILE`     | Ruta al keystore (`.keystore`)     |
| `KEYSTORE_PASSWORD` | Contraseña del keystore            |
| `KEY_ALIAS`         | Alias de la clave                  |
| `KEY_PASSWORD`      | Contraseña de la clave             |

## GitHub Actions y secrets de firma

El workflow `.github/workflows/build.yml` (raíz del monorepo) compila el
proyecto de `android/` con JDK 17 y Gradle 8.9 y sube el APK como artefacto
(`notas-apk`). Si existen los secrets de firma compila **release firmado**;
si no, compila **debug**.

Para firmar en CI, añade en el repo (*Settings → Secrets and variables →
Actions → New repository secret*):

| Secret              | Contenido                                                        |
|---------------------|------------------------------------------------------------------|
| `KEYSTORE_BASE64`   | El keystore codificado en base64: `base64 -w0 notas.keystore`    |
| `KEYSTORE_PASSWORD` | Contraseña del keystore                                          |
| `KEY_ALIAS`         | Alias de la clave                                                |
| `KEY_PASSWORD`      | Contraseña de la clave                                           |

Guarda el keystore y sus contraseñas en un sitio seguro (p. ej. tu gestor de
contraseñas): **sin esa clave no se pueden publicar actualizaciones** que
Android acepte sobre la app ya instalada. El keystore nunca debe subirse al repo.

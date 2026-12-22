package es.tejelonsos.notas

import android.app.Activity
import android.app.AlertDialog
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.provider.Settings
import android.util.Base64
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Autoactualización de la app desde el propio servidor de notas.
 *
 * Contrato con el servidor (solo al host configurado por HTTPS; con
 * Authorization Basic si hay credenciales desbloqueadas, y sin ella en la
 * primera configuración, cuando /android/ está exento de Basic Auth):
 *  - GET {baseUrl}/android/version.json ->
 *    {"versionCode":2,"versionName":"1.1","apk":"/android/notas.apk",
 *     "sha256":"<hex>","notes":"..."}
 *  - GET {baseUrl}/android/notas.apk -> APK firmado con la misma clave.
 *
 * La instalación se hace con PackageInstaller; Android pedirá una única
 * confirmación al usuario. Al ser el mismo paquete y la misma firma, se
 * conservan los datos y las credenciales guardadas.
 */
class UpdateManager(private val activity: Activity) {

    private data class RemoteVersion(
        val versionCode: Int,
        val versionName: String,
        val apkUrl: String,
        val sha256: String?,
        val notes: String?
    )

    private var checking = false
    private var downloading = false
    private var downloadCancelled = false

    // APK ya descargado y verificado esperando el permiso de instalación.
    private var pendingInstallFile: File? = null

    val currentVersionCode: Int
        get() = try {
            activity.packageManager.getPackageInfo(activity.packageName, 0).longVersionCode.toInt()
        } catch (e: Exception) {
            0
        }

    val currentVersionName: String
        get() = try {
            activity.packageManager.getPackageInfo(activity.packageName, 0).versionName ?: "?"
        } catch (e: Exception) {
            "?"
        }

    /**
     * Comprueba si hay versión nueva en segundo plano.
     * [manual] = el usuario pulsó «Buscar actualización»: se avisa también si
     * ya está al día o si falla, y se ignora la versión antes rechazada.
     * En automático, los errores son silenciosos y no se repite el aviso de
     * una versión ya rechazada con «Ahora no».
     */
    fun checkForUpdate(baseUrl: String, host: String, username: String?, password: String?, manual: Boolean) {
        if (checking || downloading) return
        checking = true
        Thread {
            val result = runCatching { fetchRemoteVersion(baseUrl, host, username, password) }
            activity.runOnUiThread {
                checking = false
                if (activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                val remote = result.getOrNull()
                when {
                    remote == null -> {
                        if (manual) {
                            val error = result.exceptionOrNull()
                            if (error is UpdateHttpException && error.code == 401) {
                                toast(
                                    "El servidor pide autenticación para buscar " +
                                        "actualizaciones (401). Configura primero tus " +
                                        "credenciales o revisa el acceso a /android/ en el servidor."
                                )
                            } else {
                                toast("No se pudo comprobar si hay actualizaciones. Revisa la conexión.")
                            }
                        }
                    }
                    remote.versionCode <= currentVersionCode -> {
                        if (manual) {
                            toast("Ya tienes la última versión ($currentVersionName).")
                        }
                    }
                    !manual && remote.versionCode == rejectedVersionCode() -> {
                        // Ya dijo «Ahora no» para esta versión: no insistir.
                    }
                    else -> showUpdateDialog(remote, host, username, password)
                }
            }
        }.start()
    }

    /** Al volver de Ajustes tras conceder el permiso de instalación. */
    fun onResume() {
        val file = pendingInstallFile ?: return
        if (!file.exists()) {
            pendingInstallFile = null
            return
        }
        if (activity.packageManager.canRequestPackageInstalls()) {
            pendingInstallFile = null
            AlertDialog.Builder(activity)
                .setTitle("Instalar actualización")
                .setMessage("Permiso concedido. ¿Instalar ahora la nueva versión de Notas?")
                .setPositiveButton("Instalar") { _, _ -> installApk(file) }
                .setNegativeButton("Ahora no", null)
                .show()
        }
    }

    // ------------------------------------------------------------- comprobación

    private fun fetchRemoteVersion(
        baseUrl: String,
        host: String,
        username: String?,
        password: String?
    ): RemoteVersion {
        val versionUrl = baseUrl.trimEnd('/') + "/android/version.json"
        requireConfiguredHttpsHost(versionUrl, host)
        val connection = openConnection(versionUrl, username, password)
        try {
            val code = connection.responseCode
            if (code != HttpURLConnection.HTTP_OK) {
                throw UpdateHttpException(code, "HTTP $code al pedir version.json")
            }
            val body = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val json = JSONObject(body)
            val apkPath = json.optString("apk", "/android/notas.apk")
            val apkUrl = resolveApkUrl(baseUrl, apkPath)
            requireConfiguredHttpsHost(apkUrl, host)
            return RemoteVersion(
                versionCode = json.getInt("versionCode"),
                versionName = json.optString("versionName", json.getInt("versionCode").toString()),
                apkUrl = apkUrl,
                sha256 = json.optString("sha256").takeIf { it.isNotBlank() },
                notes = json.optString("notes").takeIf { it.isNotBlank() }
            )
        } finally {
            connection.disconnect()
        }
    }

    private fun resolveApkUrl(baseUrl: String, apkPath: String): String {
        val base = baseUrl.trimEnd('/')
        return when {
            apkPath.startsWith("https://") -> apkPath
            apkPath.startsWith("/") -> {
                val uri = Uri.parse(base)
                val port = if (uri.port != -1) ":${uri.port}" else ""
                "https://${uri.host}$port$apkPath"
            }
            else -> "$base/$apkPath"
        }
    }

    private fun requireConfiguredHttpsHost(url: String, host: String) {
        val uri = Uri.parse(url)
        require(uri.scheme == "https" && uri.host.equals(host, ignoreCase = true)) {
            "URL de actualización fuera del host configurado"
        }
    }

    private fun openConnection(url: String, username: String?, password: String?): HttpURLConnection {
        return (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 10_000
            readTimeout = 30_000
            // Sin redirecciones automáticas: la Authorization no debe salir del host.
            instanceFollowRedirects = false
            // Sin credenciales (primera configuración) se pide sin Authorization:
            // /android/ está exento de Basic Auth en el servidor.
            if (username != null && password != null) {
                val basic = Base64.encodeToString(
                    "$username:$password".toByteArray(Charsets.UTF_8), Base64.NO_WRAP
                )
                setRequestProperty("Authorization", "Basic $basic")
            }
            setRequestProperty("Accept", "application/json, application/vnd.android.package-archive")
            setRequestProperty("User-Agent", "Notas-Android/$currentVersionName")
        }
    }

    private fun rejectedVersionCode(): Int =
        activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getInt(KEY_REJECTED_VERSION, -1)

    private fun rememberRejected(versionCode: Int) {
        activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit().putInt(KEY_REJECTED_VERSION, versionCode).apply()
    }

    private fun showUpdateDialog(
        remote: RemoteVersion,
        host: String,
        username: String?,
        password: String?
    ) {
        val message = buildString {
            append("Hay una nueva versión de Notas: ${remote.versionName} ")
            append("(tienes la $currentVersionName).")
            if (!remote.notes.isNullOrBlank()) {
                append("\n\n").append(remote.notes)
            }
            append("\n\nSe descargará e instalará sin perder tus datos ni tus credenciales; ")
            append("Android te pedirá confirmar la instalación.")
        }
        AlertDialog.Builder(activity)
            .setTitle("Nueva versión ${remote.versionName} disponible")
            .setMessage(message)
            .setPositiveButton("Actualizar") { _, _ ->
                downloadAndInstall(remote, host, username, password)
            }
            .setNegativeButton("Ahora no") { _, _ -> rememberRejected(remote.versionCode) }
            .setOnCancelListener { rememberRejected(remote.versionCode) }
            .show()
    }

    // ------------------------------------------------------------- descarga

    private fun downloadAndInstall(
        remote: RemoteVersion,
        host: String,
        username: String?,
        password: String?
    ) {
        if (downloading) return
        downloading = true
        downloadCancelled = false

        val padding = (24 * activity.resources.displayMetrics.density).toInt()
        val statusText = TextView(activity).apply { text = "Descargando actualización…" }
        val progressBar = ProgressBar(
            activity, null, android.R.attr.progressBarStyleHorizontal
        ).apply {
            max = 100
            isIndeterminate = true
        }
        val layout = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, padding / 2, padding, 0)
            addView(statusText)
            addView(progressBar)
        }
        val dialog = AlertDialog.Builder(activity)
            .setTitle("Actualizando Notas")
            .setView(layout)
            .setNegativeButton("Cancelar") { _, _ -> downloadCancelled = true }
            .setCancelable(false)
            .show()

        Thread {
            val result = runCatching {
                downloadApk(remote, host, username, password) { percent ->
                    activity.runOnUiThread {
                        if (percent >= 0) {
                            progressBar.isIndeterminate = false
                            progressBar.progress = percent
                            statusText.text = "Descargando actualización… $percent %"
                        }
                    }
                }
            }
            activity.runOnUiThread {
                downloading = false
                dialog.dismiss()
                if (activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                result.fold(
                    onSuccess = { file -> requestInstall(file) },
                    onFailure = { error ->
                        if (!downloadCancelled) {
                            toast("No se pudo descargar la actualización: ${error.message}")
                        }
                    }
                )
            }
        }.start()
    }

    private fun downloadApk(
        remote: RemoteVersion,
        host: String,
        username: String?,
        password: String?,
        onProgress: (Int) -> Unit
    ): File {
        requireConfiguredHttpsHost(remote.apkUrl, host)
        val dir = File(activity.cacheDir, "updates").apply { mkdirs() }
        val target = File(dir, "notas.apk")
        val temp = File(dir, "notas.apk.tmp")
        val connection = openConnection(remote.apkUrl, username, password).apply {
            readTimeout = 60_000
        }
        try {
            val code = connection.responseCode
            if (code == HttpURLConnection.HTTP_UNAUTHORIZED) {
                throw UpdateHttpException(
                    code,
                    "el servidor pide autenticación para descargar la actualización (401); " +
                        "configura primero tus credenciales o revisa el acceso a /android/ en el servidor"
                )
            }
            if (code != HttpURLConnection.HTTP_OK) {
                throw UpdateHttpException(code, "HTTP $code al descargar el APK")
            }
            val total = connection.contentLengthLong
            val digest = MessageDigest.getInstance("SHA-256")
            var downloaded = 0L
            var lastPercent = -1
            connection.inputStream.use { input ->
                temp.outputStream().use { output ->
                    val buffer = ByteArray(64 * 1024)
                    while (true) {
                        if (downloadCancelled) throw IllegalStateException("Descarga cancelada")
                        val read = input.read(buffer)
                        if (read == -1) break
                        output.write(buffer, 0, read)
                        digest.update(buffer, 0, read)
                        downloaded += read
                        if (total > 0) {
                            val percent = (downloaded * 100 / total).toInt()
                            if (percent != lastPercent) {
                                lastPercent = percent
                                onProgress(percent)
                            }
                        }
                    }
                }
            }
            if (downloaded == 0L) throw IllegalStateException("El APK descargado está vacío")
            val expected = remote.sha256?.lowercase()
            if (expected != null) {
                val actual = digest.digest().joinToString("") { "%02x".format(it) }
                if (actual != expected) {
                    temp.delete()
                    throw IllegalStateException(
                        "La suma SHA-256 no coincide; descarga descartada por seguridad"
                    )
                }
            }
            if (target.exists()) target.delete()
            if (!temp.renameTo(target)) {
                temp.copyTo(target, overwrite = true)
                temp.delete()
            }
            return target
        } finally {
            connection.disconnect()
        }
    }

    // ------------------------------------------------------------- instalación

    private fun requestInstall(file: File) {
        if (!activity.packageManager.canRequestPackageInstalls()) {
            pendingInstallFile = file
            AlertDialog.Builder(activity)
                .setTitle("Permiso de instalación")
                .setMessage(
                    "Para actualizarse sola, Notas necesita permiso para instalar " +
                        "aplicaciones. Actívalo en Ajustes («Permitir desde esta fuente») " +
                        "y vuelve a la app: la actualización ya está descargada."
                )
                .setPositiveButton("Abrir Ajustes") { _, _ -> openInstallPermissionSettings() }
                .setNegativeButton("Ahora no") { _, _ -> pendingInstallFile = null }
                .show()
            return
        }
        installApk(file)
    }

    private fun openInstallPermissionSettings() {
        val intent = Intent(
            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:${activity.packageName}")
        )
        try {
            activity.startActivity(intent)
        } catch (e: Exception) {
            try {
                activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES))
            } catch (e2: Exception) {
                toast("Abre Ajustes → Aplicaciones → Notas → Instalar aplicaciones desconocidas.")
            }
        }
    }

    private fun installApk(file: File) {
        val installer = activity.packageManager.packageInstaller
        var session: PackageInstaller.Session? = null
        try {
            val params = PackageInstaller.SessionParams(
                PackageInstaller.SessionParams.MODE_FULL_INSTALL
            ).apply {
                setAppPackageName(activity.packageName)
                setAppLabel("Notas")
            }
            val sessionId = installer.createSession(params)
            session = installer.openSession(sessionId)
            session.openWrite("notas.apk", 0, file.length()).use { output ->
                file.inputStream().use { input -> input.copyTo(output) }
                session.fsync(output)
            }
            val statusIntent = Intent(activity, InstallReceiver::class.java).apply {
                action = InstallReceiver.ACTION_INSTALL_STATUS
            }
            val pendingIntent = PendingIntent.getBroadcast(
                activity,
                sessionId,
                statusIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
            )
            session.commit(pendingIntent.intentSender)
            toast("Instalando actualización… confirma en la pantalla del sistema.")
        } catch (e: Exception) {
            try {
                session?.abandon()
            } catch (ignored: Exception) {
                // La sesión ya no existe; nada que abandonar.
            }
            toast("No se pudo iniciar la instalación: ${e.message}")
        } finally {
            try {
                session?.close()
            } catch (ignored: Exception) {
                // Ya cerrada.
            }
        }
    }

    private fun toast(message: String) {
        Toast.makeText(activity, message, Toast.LENGTH_LONG).show()
    }

    private class UpdateHttpException(val code: Int, message: String) :
        IllegalStateException(message)

    companion object {
        private const val PREFS = "notas_updates"
        private const val KEY_REJECTED_VERSION = "rejected_version_code"
    }
}

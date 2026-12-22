package es.tejelonsos.notas

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.DownloadManager
import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.net.Uri
import android.os.Bundle
import android.os.CancellationSignal
import android.os.Environment
import android.text.InputType
import android.text.method.PasswordTransformationMethod
import android.util.Base64
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.webkit.CookieManager
import android.webkit.HttpAuthHandler
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import java.util.concurrent.Executor
import javax.crypto.Cipher

/**
 * App envoltorio para notas.tejelonsos.es.
 *
 * - Primera ejecución: formulario (URL, usuario, contraseña) que se guarda
 *   cifrado con Android Keystore tras prompt biométrico.
 * - Aperturas siguientes: prompt de huella (o PIN del dispositivo) -> descifra
 *   -> WebView que responde al HTTP Basic Auth de NPM solo para el host configurado.
 */
class MainActivity : Activity() {

    private lateinit var store: CredentialStore
    private lateinit var updateManager: UpdateManager
    private var autoUpdateChecked = false
    private var setupAutoUpdateChecked = false
    private var webView: WebView? = null
    private var fileChooserCallback: ValueCallback<Array<Uri>>? = null

    // Credenciales en memoria solo tras desbloquear; nunca se escriben en claro.
    private var configuredUrl: String? = null
    private var configuredHost: String? = null
    private var username: String? = null
    private var password: String? = null

    // Control anti-bucle de Basic Auth: URLs para las que ya se enviaron credenciales
    // y aún no han cargado bien. Un segundo 401 para la misma URL = rechazadas.
    private val authAttemptedUrls = mutableSetOf<String>()
    private var authRejectedShown = false

    private var pendingShare: ShareData? = null
    private var promptShowing = false

    private data class ShareData(val title: String?, val text: String?, val url: String?)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = CredentialStore(this)
        updateManager = UpdateManager(this)
        pendingShare = extractShare(intent)
        if (store.hasCredentials) {
            showLockedScreen(autoPrompt = true)
        } else {
            showSetupForm(message = null)
        }
    }

    override fun onResume() {
        super.onResume()
        // Si volvemos de Ajustes tras conceder el permiso de instalación,
        // se ofrece instalar la actualización ya descargada.
        if (::updateManager.isInitialized) updateManager.onResume()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val share = extractShare(intent) ?: return
        pendingShare = share
        val view = webView
        if (view != null && username != null) {
            pendingShare = null
            view.loadUrl(shareTargetUrl(share))
        } else if (store.hasCredentials) {
            showLockedScreen(autoPrompt = true)
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val view = webView
        if (view != null && view.canGoBack()) {
            view.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    override fun onDestroy() {
        webView?.destroy()
        webView = null
        super.onDestroy()
    }

    // ------------------------------------------------------------------ pantallas

    private fun showSetupForm(message: String?) {
        webView?.destroy()
        webView = null
        val padding = dp(24)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, padding, padding, padding)
            setBackgroundColor(BG)
        }
        layout.addView(titleText("Notas"))
        layout.addView(bodyText(
            "Configura el acceso a tu servidor de notas. La contraseña se guarda " +
                "cifrada en el teléfono y solo se descifra con tu huella o el PIN del dispositivo."
        ))
        val messageView = bodyText(message ?: "").apply {
            setTextColor(Color.rgb(0xf8, 0x71, 0x71))
            visibility = if (message.isNullOrBlank()) View.GONE else View.VISIBLE
        }
        layout.addView(messageView)

        val urlField = field(
            "URL del servidor",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI or
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        ).apply {
            setText(configuredUrl ?: store.savedUrl() ?: DEFAULT_URL)
        }
        val userField = field(
            "Usuario",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_NORMAL or
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        ).apply {
            setText(username ?: "")
        }
        val passField = field(
            "Contraseña",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        ).apply {
            hint = if (password != null) "Déjala vacía para mantener la actual" else "Contraseña"
        }
        layout.addView(label("URL"))
        layout.addView(urlField)
        layout.addView(label("Usuario"))
        layout.addView(userField)
        layout.addView(label("Contraseña"))
        layout.addView(passField)

        val saveButton = Button(this).apply {
            text = "Guardar y entrar"
            setOnClickListener {
                val url = normalizeUrl(urlField.text.toString())
                val user = userField.text.toString().trim()
                val pass = passField.text.toString().ifEmpty { password ?: "" }
                when {
                    url == null -> showMessage(messageView, "La URL debe ser válida y empezar por https://")
                    user.isEmpty() -> showMessage(messageView, "Introduce el usuario.")
                    pass.isEmpty() -> showMessage(messageView, "Introduce la contraseña.")
                    else -> saveCredentials(url, user, pass, messageView)
                }
            }
        }
        layout.addView(saveButton)

        layout.addView(label("Actualizaciones"))
        layout.addView(bodyText("Versión actual de la app: ${updateManager.currentVersionName}"))
        val updateButton = Button(this).apply {
            text = "Buscar actualización"
            setOnClickListener {
                // Funciona también sin credenciales desbloqueadas (p. ej. en la
                // primera configuración): usa la URL del campo y, si hay
                // credenciales en memoria, las envía; si no, sin Authorization.
                val url = normalizeUrl(urlField.text.toString())
                    ?: configuredUrl ?: store.savedUrl() ?: DEFAULT_URL
                val host = Uri.parse(url).host
                if (host.isNullOrBlank()) {
                    Toast.makeText(
                        this@MainActivity,
                        "La URL debe ser válida y empezar por https:// para buscar actualizaciones.",
                        Toast.LENGTH_LONG
                    ).show()
                } else {
                    updateManager.checkForUpdate(url, host, username, password, manual = true)
                }
            }
        }
        layout.addView(updateButton)

        if (store.hasCredentials) {
            val deleteButton = Button(this).apply {
                text = "Borrar credenciales guardadas"
                setOnClickListener { confirmDeleteCredentials() }
            }
            layout.addView(deleteButton)
        }
        if (message == null && username != null) {
            // Venimos de ajustes con sesión desbloqueada: permitir volver sin guardar.
            val backButton = Button(this).apply {
                text = "Volver sin guardar"
                setOnClickListener { showWebView() }
            }
            layout.addView(backButton)
        }

        applySystemBarInsets(layout)
        setContentView(ScrollView(this).apply {
            setBackgroundColor(BG)
            addView(layout)
        })

        // Sin credenciales configuradas, comprobación automática silenciosa
        // una vez por apertura: así una versión con fallos en el formulario
        // puede actualizarse sin haber podido configurar el acceso.
        if (!store.hasCredentials && !setupAutoUpdateChecked) {
            setupAutoUpdateChecked = true
            val url = normalizeUrl(urlField.text.toString()) ?: DEFAULT_URL
            val host = Uri.parse(url).host
            if (!host.isNullOrBlank()) {
                updateManager.checkForUpdate(url, host, null, null, manual = false)
            }
        }
    }

    private fun showLockedScreen(autoPrompt: Boolean) {
        webView?.destroy()
        webView = null
        val padding = dp(24)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(padding, padding, padding, padding)
            setBackgroundColor(BG)
        }
        layout.addView(titleText("Notas"))
        layout.addView(bodyText("Desbloquea con tu huella para entrar en tus notas."))
        val unlockButton = Button(this).apply {
            text = "Desbloquear"
            setOnClickListener { unlock() }
        }
        layout.addView(unlockButton)
        val settingsButton = Button(this).apply {
            text = "Cambiar credenciales"
            setOnClickListener { showSetupForm(null) }
        }
        layout.addView(settingsButton)
        applySystemBarInsets(layout)
        setContentView(layout)
        if (autoPrompt) {
            layout.post { unlock() }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun showWebView() {
        val url = configuredUrl ?: return showSetupForm(null)

        // Sin barra superior nativa: la cabecera web ya identifica la app y
        // duplicarla robaba pantalla útil. Las acciones propias de la app
        // quedan en un botón flotante discreto sobre la esquina inferior.
        val root = FrameLayout(this).apply {
            setBackgroundColor(BG)
        }

        val view = WebView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
            )
            settings.apply {
                javaScriptEnabled = true
                domStorageEnabled = true
                allowFileAccess = false
                allowContentAccess = true
                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                setSupportZoom(true)
                builtInZoomControls = true
                displayZoomControls = false
                mediaPlaybackRequiresUserGesture = true
                safeBrowsingEnabled = true
            }
            webViewClient = NotasWebViewClient()
            webChromeClient = NotasChromeClient()
            setDownloadListener { downloadUrl, userAgent, contentDisposition, mimeType, _ ->
                startDownload(downloadUrl, userAgent, contentDisposition, mimeType)
            }
        }
        webView = view
        root.addView(view)
        root.addView(floatingOptionsButton())
        // Los insets se aplican a la raíz: WebView y botón flotante quedan
        // dentro del área segura y el botón sube por encima del teclado.
        applySystemBarInsets(root)
        setContentView(root)

        authAttemptedUrls.clear()
        authRejectedShown = false
        val share = pendingShare
        pendingShare = null
        view.loadUrl(if (share != null) shareTargetUrl(share) else url)

        if (!autoUpdateChecked) {
            autoUpdateChecked = true
            val host = configuredHost
            val user = username
            val pass = password
            if (host != null && user != null && pass != null) {
                updateManager.checkForUpdate(url, host, user, pass, manual = false)
            }
        }
    }

    // ------------------------------------------------------------------ biometría

    private fun saveCredentials(url: String, user: String, pass: String, messageView: TextView) {
        if (!biometricAvailable(messageView)) return
        val cipher = try {
            store.prepareEncryptCipher()
        } catch (e: Exception) {
            showMessage(messageView, "No se pudo crear la clave segura: ${e.message}")
            return
        }
        showPrompt(
            title = "Guardar credenciales",
            subtitle = "Confirma con tu huella o el PIN del dispositivo",
            cipher = cipher,
            onSuccess = { authenticatedCipher ->
                try {
                    store.saveEncrypted(url, authenticatedCipher, user, pass)
                    configuredUrl = url
                    configuredHost = Uri.parse(url).host
                    username = user
                    password = pass
                    Toast.makeText(this, "Credenciales guardadas", Toast.LENGTH_SHORT).show()
                    showWebView()
                } catch (e: Exception) {
                    showMessage(messageView, "No se pudieron guardar las credenciales: ${e.message}")
                }
            },
            onError = { error -> showMessage(messageView, error) }
        )
    }

    private fun unlock() {
        if (promptShowing) return
        val cipher = try {
            store.prepareDecryptCipher()
        } catch (e: Exception) {
            // Clave invalidada (nueva huella registrada, etc.): reconfigurar.
            store.clear()
            showSetupForm(
                "La clave segura ya no es válida (por ejemplo, se registró una huella nueva). " +
                    "Vuelve a introducir tus credenciales."
            )
            return
        }
        if (cipher == null) {
            showSetupForm(null)
            return
        }
        showPrompt(
            title = "Notas",
            subtitle = "Desbloquea con tu huella o el PIN del dispositivo",
            cipher = cipher,
            onSuccess = { authenticatedCipher ->
                val credentials = runCatching { store.decrypt(authenticatedCipher) }.getOrNull()
                val url = store.savedUrl()
                if (credentials == null || url == null) {
                    store.clear()
                    showSetupForm("No se pudieron descifrar las credenciales. Vuelve a configurarlas.")
                } else {
                    configuredUrl = url
                    configuredHost = Uri.parse(url).host
                    username = credentials.first
                    password = credentials.second
                    showWebView()
                }
            },
            onError = { error ->
                Toast.makeText(this, error, Toast.LENGTH_LONG).show()
            }
        )
    }

    private fun biometricAvailable(messageView: TextView): Boolean {
        val manager = getSystemService(BiometricManager::class.java)
        val result = manager?.canAuthenticate(
            BiometricManager.Authenticators.BIOMETRIC_STRONG or
                BiometricManager.Authenticators.DEVICE_CREDENTIAL
        )
        if (result != BiometricManager.BIOMETRIC_SUCCESS) {
            showMessage(
                messageView,
                "Este dispositivo no tiene huella ni PIN/patrón configurado. " +
                    "Configura un bloqueo de pantalla seguro para poder guardar la contraseña."
            )
            return false
        }
        return true
    }

    private fun showPrompt(
        title: String,
        subtitle: String,
        cipher: Cipher,
        onSuccess: (Cipher) -> Unit,
        onError: (String) -> Unit
    ) {
        if (promptShowing) return
        promptShowing = true
        val executor = Executor { command -> runOnUiThread(command) }
        val prompt = BiometricPrompt.Builder(this)
            .setTitle(title)
            .setSubtitle(subtitle)
            .setAllowedAuthenticators(
                BiometricManager.Authenticators.BIOMETRIC_STRONG or
                    BiometricManager.Authenticators.DEVICE_CREDENTIAL
            )
            .build()
        prompt.authenticate(
            BiometricPrompt.CryptoObject(cipher),
            CancellationSignal(),
            executor,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    promptShowing = false
                    val authenticatedCipher = result.cryptoObject?.cipher
                    if (authenticatedCipher != null) {
                        onSuccess(authenticatedCipher)
                    } else {
                        onError("Autenticación sin clave asociada. Inténtalo de nuevo.")
                    }
                }

                override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                    promptShowing = false
                    // Cancelación por el usuario: no es un error que haya que gritar.
                    if (errorCode != BiometricPrompt.BIOMETRIC_ERROR_USER_CANCELED &&
                        errorCode != BiometricPrompt.BIOMETRIC_ERROR_CANCELED
                    ) {
                        onError(errString.toString())
                    }
                }
            }
        )
    }

    private fun confirmDeleteCredentials() {
        AlertDialog.Builder(this)
            .setTitle("Borrar credenciales")
            .setMessage("Se borrarán la URL, el usuario y la contraseña guardados en este teléfono.")
            .setPositiveButton("Borrar") { _, _ ->
                store.clear()
                configuredUrl = null
                configuredHost = null
                username = null
                password = null
                Toast.makeText(this, "Credenciales borradas", Toast.LENGTH_SHORT).show()
                showSetupForm(null)
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    // ------------------------------------------------------------------ WebView

    private inner class NotasWebViewClient : WebViewClient() {

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val uri = request.url
            val host = configuredHost
            if (uri.scheme == "https" && host != null && uri.host.equals(host, ignoreCase = true)) {
                return false // Navegación interna: mismo host por HTTPS.
            }
            // Enlaces externos (otro host, http, mailto, tel...) al navegador/apps del sistema.
            return try {
                startActivity(Intent(Intent.ACTION_VIEW, uri))
                true
            } catch (e: Exception) {
                true
            }
        }

        override fun onReceivedHttpAuthRequest(
            view: WebView,
            handler: HttpAuthHandler,
            host: String,
            realm: String?
        ) {
            val expectedHost = configuredHost
            val user = username
            val pass = password
            val currentUrl = view.url ?: configuredUrl ?: ""
            val isConfiguredHttpsHost = expectedHost != null &&
                host.equals(expectedHost, ignoreCase = true) &&
                (configuredUrl?.startsWith("https://") == true)
            if (!isConfiguredHttpsHost || user == null || pass == null) {
                handler.cancel()
                return
            }
            if (currentUrl in authAttemptedUrls) {
                // Segundo 401 para la misma URL: credenciales rechazadas, sin bucle.
                handler.cancel()
                onAuthRejected()
                return
            }
            authAttemptedUrls.add(currentUrl)
            handler.proceed(user, pass)
        }

        override fun onReceivedHttpError(
            view: WebView,
            request: WebResourceRequest,
            errorResponse: WebResourceResponse
        ) {
            if (request.isForMainFrame && errorResponse.statusCode == 401 &&
                authAttemptedUrls.isNotEmpty()
            ) {
                onAuthRejected()
            }
        }

        override fun onReceivedError(
            view: WebView,
            request: WebResourceRequest,
            error: WebResourceError
        ) {
            if (request.isForMainFrame) {
                Toast.makeText(
                    this@MainActivity,
                    "No se pudo cargar la página: ${error.description}",
                    Toast.LENGTH_LONG
                ).show()
            }
        }

        override fun onPageFinished(view: WebView, url: String?) {
            // Carga correcta: las credenciales valen, se limpia el control anti-bucle.
            if (url != null) authAttemptedUrls.remove(url)
        }
    }

    private fun onAuthRejected() {
        if (authRejectedShown) return
        authRejectedShown = true
        runOnUiThread {
            showSetupForm(
                "El servidor ha rechazado el usuario o la contraseña. " +
                    "Comprueba las credenciales y vuelve a guardarlas."
            )
        }
    }

    private inner class NotasChromeClient : WebChromeClient() {
        override fun onShowFileChooser(
            webView: WebView,
            filePathCallback: ValueCallback<Array<Uri>>,
            fileChooserParams: FileChooserParams
        ): Boolean {
            fileChooserCallback?.onReceiveValue(null)
            fileChooserCallback = filePathCallback
            return try {
                val intent = fileChooserParams.createIntent()
                @Suppress("DEPRECATION")
                startActivityForResult(intent, REQUEST_FILE_CHOOSER)
                true
            } catch (e: Exception) {
                fileChooserCallback = null
                false
            }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQUEST_FILE_CHOOSER) return
        val callback = fileChooserCallback ?: return
        fileChooserCallback = null
        val uris: Array<Uri>? = when {
            resultCode != RESULT_OK || data == null -> null
            data.clipData != null -> {
                val clip = data.clipData!!
                Array(clip.itemCount) { i -> clip.getItemAt(i).uri }
            }
            data.data != null -> arrayOf(data.data!!)
            else -> null
        }
        callback.onReceiveValue(uris)
    }

    private fun startDownload(
        url: String,
        userAgent: String?,
        contentDisposition: String?,
        mimeType: String?
    ) {
        try {
            val uri = Uri.parse(url)
            val request = DownloadManager.Request(uri).apply {
                setMimeType(mimeType)
                if (!userAgent.isNullOrBlank()) addRequestHeader("User-Agent", userAgent)
                // Authorization Basic solo para el host configurado por HTTPS.
                val host = configuredHost
                val user = username
                val pass = password
                if (uri.scheme == "https" && host != null &&
                    uri.host.equals(host, ignoreCase = true) && user != null && pass != null
                ) {
                    val basic = Base64.encodeToString(
                        "$user:$pass".toByteArray(Charsets.UTF_8), Base64.NO_WRAP
                    )
                    addRequestHeader("Authorization", "Basic $basic")
                }
                val cookie = CookieManager.getInstance().getCookie(url)
                if (!cookie.isNullOrBlank()) addRequestHeader("Cookie", cookie)
                val fileName = URLUtil.guessFileName(url, contentDisposition, mimeType)
                setTitle(fileName)
                setDescription("Descargando desde Notas")
                setNotificationVisibility(
                    DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED
                )
                setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, fileName)
            }
            val manager = getSystemService(DownloadManager::class.java)
            manager?.enqueue(request)
            Toast.makeText(this, "Descarga iniciada", Toast.LENGTH_SHORT).show()
        } catch (e: Exception) {
            Toast.makeText(this, "No se pudo iniciar la descarga: ${e.message}", Toast.LENGTH_LONG)
                .show()
        }
    }

    // ------------------------------------------------------------------ utilidades

    private fun extractShare(intent: Intent?): ShareData? {
        if (intent?.action != Intent.ACTION_SEND || intent.type != "text/plain") return null
        val text = intent.getStringExtra(Intent.EXTRA_TEXT)
        val title = intent.getStringExtra(Intent.EXTRA_SUBJECT)
        if (text.isNullOrBlank() && title.isNullOrBlank()) return null
        // Si el texto compartido es/contiene una URL, se pasa como url y se
        // retira del texto: si no, el servidor guarda el enlace org
        // [[url][título]] y además la URL suelta duplicada debajo (al
        // compartir desde el navegador, EXTRA_TEXT es solo la URL). Solo se
        // retira la primera URL; si el texto traía más, quedan en el texto.
        val match = text?.let { URL_REGEX.find(it) }
        val cleanText = if (text == null || match == null) {
            text
        } else {
            text.removeRange(match.range)
                .replace(Regex("[ \\t]{2,}"), " ")
                .replace(Regex("\\n{3,}"), "\n\n")
                .trim()
                .ifBlank { null }
        }
        return ShareData(title = title, text = cleanText, url = match?.value)
    }

    private fun shareTargetUrl(share: ShareData): String {
        val base = (configuredUrl ?: DEFAULT_URL).trimEnd('/')
        return Uri.parse("$base/share-target").buildUpon().apply {
            share.title?.let { appendQueryParameter("title", it) }
            share.text?.let { appendQueryParameter("text", it) }
            share.url?.let { appendQueryParameter("url", it) }
        }.build().toString()
    }

    private fun normalizeUrl(raw: String): String? {
        var value = raw.trim()
        if (value.isEmpty()) return null
        if (!value.contains("://")) value = "https://$value"
        val uri = Uri.parse(value)
        if (uri.scheme != "https" || uri.host.isNullOrBlank()) return null
        // Sin ruta por defecto: se entra por la raíz y la web redirige donde toque.
        return if (uri.path.isNullOrBlank() || uri.path == "/") {
            "https://${uri.host}" + if (uri.port != -1) ":${uri.port}" else ""
        } else {
            value.trimEnd('/')
        }
    }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    /**
     * Con targetSdk 35 la ventana es edge-to-edge: sin esto, el contenido se
     * dibuja bajo la barra de estado y la de navegación. Se suma el inset del
     * sistema al padding base que ya tenga la vista (capturado una sola vez,
     * para no acumularlo en cada dispatch) y el fondo oscuro de la vista raíz
     * sigue cubriendo la zona de las barras. Cada pantalla crea su vista y su
     * listener antes de setContentView, así que no se pierde al cambiar.
     * El inset del teclado (IME) se incluye para que el contenido quede por
     * encima del teclado en el formulario y en la WebView.
     */
    private fun applySystemBarInsets(view: View) {
        val baseLeft = view.paddingLeft
        val baseTop = view.paddingTop
        val baseRight = view.paddingRight
        val baseBottom = view.paddingBottom
        view.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(
                WindowInsets.Type.statusBars() or
                    WindowInsets.Type.navigationBars() or
                    WindowInsets.Type.displayCutout()
            )
            val imeBottom = insets.getInsets(WindowInsets.Type.ime()).bottom
            v.setPadding(
                baseLeft + bars.left,
                baseTop + bars.top,
                baseRight + bars.right,
                baseBottom + maxOf(bars.bottom, imeBottom)
            )
            WindowInsets.CONSUMED
        }
        // Si la vista ya está adjunta (recreación), pedir el dispatch ahora.
        if (view.isAttachedToWindow) view.requestApplyInsets()
    }

    private fun titleText(text: String): TextView = TextView(this).apply {
        this.text = text
        textSize = 28f
        setTextColor(TEXT)
        setPadding(0, dp(8), 0, dp(8))
    }

    private fun bodyText(text: String): TextView = TextView(this).apply {
        this.text = text
        textSize = 15f
        setTextColor(MUTED)
        setPadding(0, dp(4), 0, dp(12))
    }

    private fun label(text: String): TextView = TextView(this).apply {
        this.text = text
        textSize = 14f
        setTextColor(MUTED)
        setPadding(0, dp(12), 0, dp(4))
    }

    private fun field(hintText: String, inputType: Int): EditText = EditText(this).apply {
        hint = hintText
        // maxLines en vez de isSingleLine: setSingleLine puede resetear el
        // inputType (y con él el enmascarado de la contraseña).
        maxLines = 1
        this.inputType = inputType
        val variation = inputType and InputType.TYPE_MASK_VARIATION
        if (variation == InputType.TYPE_TEXT_VARIATION_PASSWORD ||
            variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
        ) {
            transformationMethod = PasswordTransformationMethod.getInstance()
        }
        setTextColor(TEXT)
        setHintTextColor(MUTED)
        setBackgroundColor(SURFACE)
        setPadding(dp(12), dp(12), dp(12), dp(12))
    }

    private fun floatingOptionsButton(): Button = Button(this).apply {
        text = "⋯"
        contentDescription = "Opciones de la app"
        textSize = 22f
        setTextColor(TEXT)
        gravity = Gravity.CENTER
        minWidth = 0
        minHeight = 0
        minimumWidth = 0
        minimumHeight = 0
        setPadding(0, 0, 0, dp(4))
        background = GradientDrawable().apply {
            shape = GradientDrawable.OVAL
            setColor(Color.argb(204, 0x1e, 0x29, 0x3b))
            setStroke(dp(1), Color.argb(90, 0x94, 0xa3, 0xb8))
        }
        elevation = dp(4).toFloat()
        layoutParams = FrameLayout.LayoutParams(dp(44), dp(44)).apply {
            gravity = Gravity.BOTTOM or Gravity.END
            setMargins(dp(16), dp(16), dp(16), dp(16))
        }
        setOnClickListener { showAppOptions() }
    }

    private fun showAppOptions() {
        val options = arrayOf("Recargar", "Ajustes de la app", "Buscar actualización")
        AlertDialog.Builder(this)
            .setTitle("Notas")
            .setItems(options) { _, which ->
                when (which) {
                    0 -> webView?.reload()
                    1 -> showSetupForm(null)
                    2 -> {
                        val url = configuredUrl
                        val host = configuredHost
                        if (url != null && !host.isNullOrBlank()) {
                            updateManager.checkForUpdate(
                                url, host, username, password, manual = true
                            )
                        } else {
                            showSetupForm(null)
                        }
                    }
                }
            }
            .show()
    }

    private fun showMessage(view: TextView, message: String) {
        view.text = message
        view.visibility = View.VISIBLE
    }

    companion object {
        private const val DEFAULT_URL = "https://notas.tejelonsos.es"
        private const val REQUEST_FILE_CHOOSER = 1001
        private val BG = Color.rgb(0x0f, 0x17, 0x2a)
        private val SURFACE = Color.rgb(0x1e, 0x29, 0x3b)
        private val TEXT = Color.rgb(0xf1, 0xf5, 0xf9)
        private val MUTED = Color.rgb(0x94, 0xa3, 0xb8)
        private val URL_REGEX = Regex("""https?://[^\s]+""")
    }
}

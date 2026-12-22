package es.tejelonsos.notas

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Guarda usuario/contraseña cifrados con una clave AES-GCM de Android Keystore
 * que exige autenticación del usuario (huella fuerte o credencial del dispositivo)
 * en cada uso, mediante CryptoObject de BiometricPrompt.
 *
 * En SharedPreferences solo quedan la URL (no secreta), el IV y el texto cifrado.
 * La clave se invalida si se registra una huella nueva.
 */
class CredentialStore(context: Context) {

    private val prefs: SharedPreferences =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    val hasCredentials: Boolean
        get() = prefs.contains(KEY_IV) && prefs.contains(KEY_DATA) && prefs.contains(KEY_URL)

    fun savedUrl(): String? = prefs.getString(KEY_URL, null)

    /**
     * Crea una clave nueva y devuelve el Cipher de cifrado listo para pasarlo
     * como CryptoObject al prompt biométrico. Tras autenticar, llamar a [saveEncrypted].
     */
    fun prepareEncryptCipher(): Cipher {
        // Clave nueva con alias distinto: la anterior solo se borra cuando el
        // guardado termina bien, así cancelar el prompt no rompe las
        // credenciales que ya hubiera guardadas.
        pendingAlias = KEY_ALIAS + "_" + System.currentTimeMillis()
        val key = generateKey(pendingAlias!!)
        return Cipher.getInstance(TRANSFORMATION).apply {
            init(Cipher.ENCRYPT_MODE, key)
        }
    }

    /** Cifra y guarda las credenciales con el Cipher ya autenticado por el prompt. */
    fun saveEncrypted(url: String, cipher: Cipher, username: String, password: String) {
        val payload = (username + SEPARATOR + password).toByteArray(Charsets.UTF_8)
        val ciphertext = cipher.doFinal(payload)
        val previousAlias = currentAlias()
        val newAlias = pendingAlias ?: KEY_ALIAS
        prefs.edit()
            .putString(KEY_URL, url)
            .putString(KEY_IV, Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString(KEY_DATA, Base64.encodeToString(ciphertext, Base64.NO_WRAP))
            .putString(KEY_ALIAS_PREF, newAlias)
            .apply()
        pendingAlias = null
        if (previousAlias != newAlias) deleteKey(previousAlias)
    }

    /**
     * Devuelve el Cipher de descifrado listo para el CryptoObject del prompt,
     * o null si no hay credenciales guardadas.
     * @throws KeyPermanentlyInvalidatedException si la clave se invalidó
     *         (p. ej. se registró una huella nueva); hay que volver a configurar.
     */
    fun prepareDecryptCipher(): Cipher? {
        val ivBase64 = prefs.getString(KEY_IV, null) ?: return null
        if (!prefs.contains(KEY_DATA)) return null
        val key = loadKey() ?: return null
        val iv = Base64.decode(ivBase64, Base64.NO_WRAP)
        return Cipher.getInstance(TRANSFORMATION).apply {
            init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(GCM_TAG_BITS, iv))
        }
    }

    /** Descifra con el Cipher ya autenticado. Devuelve (usuario, contraseña). */
    fun decrypt(cipher: Cipher): Pair<String, String>? {
        val dataBase64 = prefs.getString(KEY_DATA, null) ?: return null
        val plaintext = cipher.doFinal(Base64.decode(dataBase64, Base64.NO_WRAP))
        val parts = String(plaintext, Charsets.UTF_8).split(SEPARATOR, limit = 2)
        if (parts.size != 2) return null
        return parts[0] to parts[1]
    }

    /** Borra credenciales guardadas y la clave del Keystore. */
    fun clear() {
        val alias = currentAlias()
        prefs.edit().clear().apply()
        deleteKey(alias)
        pendingAlias?.let { deleteKey(it) }
        pendingAlias = null
    }

    private var pendingAlias: String? = null

    private fun currentAlias(): String = prefs.getString(KEY_ALIAS_PREF, KEY_ALIAS) ?: KEY_ALIAS

    private fun generateKey(alias: String): SecretKey {
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        val spec = KeyGenParameterSpec.Builder(
            alias,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            // Autenticación obligatoria en cada uso (CryptoObject), huella o PIN/patrón.
            // En setUserAuthenticationParameters el timeout 0 significa
            // "autenticar en cada uso"; el -1 era de la API antigua
            // setUserAuthenticationValidityDurationSeconds y aquí es inválido.
            .setUserAuthenticationRequired(true)
            .setUserAuthenticationParameters(
                0,
                KeyProperties.AUTH_BIOMETRIC_STRONG or KeyProperties.AUTH_DEVICE_CREDENTIAL
            )
            // Si se registra una huella nueva, la clave deja de servir.
            .setInvalidatedByBiometricEnrollment(true)
            .build()
        generator.init(spec)
        return generator.generateKey()
    }

    private fun loadKey(): SecretKey? {
        val keyStore = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        return keyStore.getKey(currentAlias(), null) as? SecretKey
    }

    private fun deleteKey(alias: String) {
        runCatching {
            val keyStore = KeyStore.getInstance(KEYSTORE).apply { load(null) }
            if (keyStore.containsAlias(alias)) keyStore.deleteEntry(alias)
        }
    }

    companion object {
        private const val PREFS_NAME = "notas_credentials"
        private const val KEY_URL = "url"
        private const val KEY_IV = "iv"
        private const val KEY_DATA = "data"
        private const val KEY_ALIAS_PREF = "key_alias"
        private const val KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "notas_credentials_key"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val GCM_TAG_BITS = 128
        private const val SEPARATOR = "\u0000"
    }
}

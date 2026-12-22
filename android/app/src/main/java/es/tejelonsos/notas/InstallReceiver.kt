package es.tejelonsos.notas

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.widget.Toast

/**
 * Recibe el resultado de la sesión de instalación de la autoactualización.
 * En STATUS_PENDING_USER_ACTION hay que lanzar el intent de confirmación
 * que manda el sistema; el resto se informa con un aviso.
 */
class InstallReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_INSTALL_STATUS) return
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirmIntent = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                if (confirmIntent != null) {
                    confirmIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    try {
                        context.startActivity(confirmIntent)
                    } catch (e: Exception) {
                        toast(context, "No se pudo abrir la confirmación de instalación.")
                    }
                }
            }
            PackageInstaller.STATUS_SUCCESS -> {
                toast(context, "Notas actualizada correctamente.")
            }
            PackageInstaller.STATUS_FAILURE_ABORTED -> {
                toast(context, "Actualización cancelada.")
            }
            else -> {
                toast(
                    context,
                    "No se pudo instalar la actualización" +
                        (if (!message.isNullOrBlank()) ": $message" else ".")
                )
            }
        }
    }

    private fun toast(context: Context, message: String) {
        Toast.makeText(context, message, Toast.LENGTH_LONG).show()
    }

    companion object {
        const val ACTION_INSTALL_STATUS = "es.tejelonsos.notas.INSTALL_STATUS"
    }
}

package app.encore.android

import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.core.content.FileProvider
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * New versions of the app come from your Encore server (tools/update.sh puts each GitHub build
 * there), so this works even though the GitHub repository is private.
 */
object Updater {
    private const val EVERY_MS = 6 * 60 * 60 * 1000L
    private var busy = false
    private var installAfterPermission: File? = null

    private fun sp(c: Context) = c.getSharedPreferences("encore", Context.MODE_PRIVATE)

    /** On app start / return: look at most every few hours, and don't nag about a build you said "Later" to today. */
    fun maybeCheck(activity: MainActivity) {
        installAfterPermission?.let { f ->
            installAfterPermission = null
            if (canInstall(activity)) install(activity, f)
            return
        }
        val last = sp(activity).getLong("updateCheckedAt", 0)
        if (System.currentTimeMillis() - last < EVERY_MS) return
        check(activity, manual = false)
    }

    fun check(activity: MainActivity, manual: Boolean) {
        if (busy || Prefs.server(activity) == null) return
        busy = true
        thread {
            val result = runCatching { Http.getJson(activity, "/api/android/latest") }
            activity.runOnUiThread {
                busy = false
                sp(activity).edit().putLong("updateCheckedAt", System.currentTimeMillis()).apply()
                val info = result.getOrNull()
                if (info == null) {
                    if (manual) toast(activity, "Couldn't check for updates: ${result.exceptionOrNull()?.message}")
                    return@runOnUiThread
                }
                val code = info.optInt("versionCode")
                val name = info.optString("versionName").ifEmpty { "build $code" }
                if (code <= BuildConfig.VERSION_CODE) {
                    if (manual) toast(activity, if (code == 0) "Your Encore server doesn't have the app yet. Run tools/update.sh on the server." else "Encore is up to date (${BuildConfig.VERSION_NAME})")
                    return@runOnUiThread
                }
                val skipped = sp(activity).getInt("updateSkipped", 0)
                val skippedAt = sp(activity).getLong("updateSkippedAt", 0)
                if (!manual && skipped == code && System.currentTimeMillis() - skippedAt < 24 * 60 * 60 * 1000L) return@runOnUiThread
                AlertDialog.Builder(activity)
                    .setTitle("Update Encore?")
                    .setMessage("Version $name is ready (you have ${BuildConfig.VERSION_NAME}). Music stops for a moment while it installs.")
                    .setPositiveButton("Update") { _, _ -> download(activity, code, info.optLong("size")) }
                    .setNegativeButton("Later") { _, _ ->
                        sp(activity).edit().putInt("updateSkipped", code).putLong("updateSkippedAt", System.currentTimeMillis()).apply()
                    }
                    .show()
            }
        }
    }

    private fun download(activity: MainActivity, code: Int, size: Long) {
        busy = true
        toast(activity, "Downloading the update…")
        thread {
            val dir = File(activity.cacheDir, "updates").apply { mkdirs() }
            dir.listFiles()?.forEach { it.delete() }
            val file = File(dir, "Encore-$code.apk")
            val result = runCatching {
                val base = Prefs.server(activity)!!
                val conn = URL("$base/api/android/apk").openConnection() as HttpURLConnection
                try {
                    conn.connectTimeout = 15_000
                    conn.readTimeout = 60_000
                    conn.setRequestProperty("User-Agent", Http.userAgent)
                    Http.cookie(base)?.let { conn.setRequestProperty("Cookie", it) }
                    if (conn.responseCode != 200) throw java.io.IOException("HTTP ${conn.responseCode}")
                    conn.inputStream.use { input -> file.outputStream().use { input.copyTo(it) } }
                } finally {
                    conn.disconnect()
                }
                if (size > 0 && file.length() != size) throw java.io.IOException("download was cut short")
            }
            activity.runOnUiThread {
                busy = false
                if (result.isFailure) {
                    toast(activity, "Couldn't download the update: ${result.exceptionOrNull()?.message}")
                    return@runOnUiThread
                }
                if (canInstall(activity)) install(activity, file)
                else askPermission(activity, file)
            }
        }
    }

    private fun canInstall(c: Context) = Build.VERSION.SDK_INT < 26 || c.packageManager.canRequestPackageInstalls()

    private fun askPermission(activity: MainActivity, file: File) {
        AlertDialog.Builder(activity)
            .setTitle("One more step")
            .setMessage("Android needs your OK for Encore to install its own updates. Turn on \"Allow from this source\", then come back.")
            .setPositiveButton("Open settings") { _, _ ->
                installAfterPermission = file
                activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${activity.packageName}")))
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun install(activity: MainActivity, file: File) {
        val uri = FileProvider.getUriForFile(activity, "${activity.packageName}.files", file)
        val intent = Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        runCatching { activity.startActivity(intent) }
            .onFailure { toast(activity, "Couldn't open the installer: ${it.message}") }
    }

    private fun toast(c: Context, s: String) = Toast.makeText(c, s, Toast.LENGTH_LONG).show()
}

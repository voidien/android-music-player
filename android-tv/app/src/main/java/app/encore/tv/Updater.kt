package app.encore.tv

import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.core.content.FileProvider
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * (From the Encore music app.) New versions of the app come from your Encore server (tools/update.sh puts each GitHub build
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

    /** [direct]: the page's Update button already showed what's new: download and install without asking again. */
    fun check(activity: MainActivity, manual: Boolean, direct: Boolean = false) {
        val server = Prefs.server(activity) ?: return
        if (busy) return
        if (!secure(server)) {
            // over plain http:// anyone on the same Wi-Fi could hand the phone another build
            if (manual) toast(activity, "Updates only download over your server's https:// address (Tailscale). Change the server address on the Account page to update.")
            return
        }
        busy = true
        thread {
            val result = runCatching { Http.getJson(activity, "/api/tv/android/latest") }
            activity.runOnUiThread {
                busy = false
                if (activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                sp(activity).edit().putLong("updateCheckedAt", System.currentTimeMillis()).apply()
                val info = result.getOrNull()
                if (info == null) {
                    if (manual) toast(activity, "Couldn't check for updates: ${result.exceptionOrNull()?.message}")
                    return@runOnUiThread
                }
                val code = info.optInt("versionCode")
                val name = info.optString("versionName").ifEmpty { "build $code" }
                if (code <= BuildConfig.VERSION_CODE) {
                    if (manual) toast(activity, if (code == 0) "Your Encore server doesn't have Encore TV yet. Run tools/update.sh on the server." else "Encore TV is up to date (${BuildConfig.VERSION_NAME})")
                    return@runOnUiThread
                }
                if (direct) return@runOnUiThread download(activity, code, info.optLong("size"))
                // newer builds with nothing of this app's own (it was only rebuilt): not worth asking about
                if (!manual && info.has("changes") && whatsNew(info).isEmpty()) return@runOnUiThread
                val skipped = sp(activity).getInt("updateSkipped", 0)
                val skippedAt = sp(activity).getLong("updateSkippedAt", 0)
                if (!manual && skipped == code && System.currentTimeMillis() - skippedAt < 24 * 60 * 60 * 1000L) return@runOnUiThread
                MaterialAlertDialogBuilder(activity)
                    .setTitle("Update Encore TV?")
                    .setMessage("Version $name is ready (you have ${BuildConfig.VERSION_NAME}). Playback stops for a moment while it installs." + whatsNew(info))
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
            val file = File(dir, "EncoreTV-$code.apk")
            val result = runCatching {
                val base = Prefs.server(activity)!!
                if (!secure(base)) throw java.io.IOException("updates need the https:// address")
                val conn = URL("$base/api/tv/android/apk").openConnection() as HttpURLConnection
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
                checkApk(activity, file)
            }
            if (result.isFailure) file.delete()
            activity.runOnUiThread {
                busy = false
                if (activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                if (result.isFailure) {
                    toast(activity, "Couldn't download the update: ${result.exceptionOrNull()?.message}")
                    return@runOnUiThread
                }
                if (canInstall(activity)) install(activity, file)
                else askPermission(activity, file)
            }
        }
    }

    /**
     * Only install an Encore built with the same signing key as this one, and newer. Anyone who can
     * get between the phone and the server (plain http:// at home) can't swap in another app.
     */
    private fun checkApk(c: Context, file: File) {
        val pm = c.packageManager
        val apk = archiveInfo(pm, file.path) ?: throw java.io.IOException("that isn't an Android app")
        if (apk.packageName != c.packageName) throw java.io.IOException("that isn't Encore TV")
        val mine = installedInfo(pm, c.packageName)
        @Suppress("DEPRECATION")
        if (apk.versionCode <= mine.versionCode) throw java.io.IOException("that build isn't newer")
        val theirs = signers(apk)
        // equal keys, or (after a key rotation) the new build's history includes this app's key
        if (theirs.isEmpty() || !theirs.containsAll(signers(mine, current = true))) {
            throw java.io.IOException("it isn't signed like this app, so it wasn't installed")
        }
    }

    @Suppress("DEPRECATION")
    private fun archiveInfo(pm: PackageManager, path: String): PackageInfo? {
        if (Build.VERSION.SDK_INT >= 28) {
            val p = pm.getPackageArchiveInfo(path, PackageManager.GET_SIGNING_CERTIFICATES)
            if (p?.signingInfo != null) return p
        }
        return pm.getPackageArchiveInfo(path, PackageManager.GET_SIGNATURES)
    }

    @Suppress("DEPRECATION")
    private fun installedInfo(pm: PackageManager, name: String): PackageInfo =
        if (Build.VERSION.SDK_INT >= 28) pm.getPackageInfo(name, PackageManager.GET_SIGNING_CERTIFICATES)
        else pm.getPackageInfo(name, PackageManager.GET_SIGNATURES)

    @Suppress("DEPRECATION")
    /** The keys a package is signed with; with [current] false also the older keys it rotated from. */
    private fun signers(p: PackageInfo, current: Boolean = false): Set<String> {
        val si = if (Build.VERSION.SDK_INT >= 28) p.signingInfo else null
        val sigs = when {
            si == null -> p.signatures
            current || si.hasMultipleSigners() -> si.apkContentsSigners
            else -> si.signingCertificateHistory
        }
        return (sigs ?: emptyArray()).map { it.toCharsString() }.toSet()
    }

    private fun secure(server: String) = server.startsWith("https://", ignoreCase = true)

    private fun canInstall(c: Context) = Build.VERSION.SDK_INT < 26 || c.packageManager.canRequestPackageInstalls()

    private fun askPermission(activity: MainActivity, file: File) {
        MaterialAlertDialogBuilder(activity)
            .setTitle("One more step")
            .setMessage("Android needs your OK for Encore TV to install its own updates. Turn on \"Allow from this source\", then come back.")
            .setPositiveButton("Open settings") { _, _ ->
                installAfterPermission = file
                // (some TV boxes have no such settings screen: then the general settings, with a hint)
                runCatching { activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${activity.packageName}"))) }
                    .onFailure {
                        runCatching { activity.startActivity(Intent(Settings.ACTION_SETTINGS)) }
                        android.widget.Toast.makeText(activity, "In Settings, find Apps → special access → Install unknown apps, and allow this app", android.widget.Toast.LENGTH_LONG).show()
                    }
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

    /** What changed in every build newer than this one (version.json "changes", newest first). */
    private fun whatsNew(info: org.json.JSONObject): String {
        val builds = info.optJSONArray("changes") ?: return ""
        val lines = LinkedHashSet<String>()
        for (i in 0 until builds.length()) {
            val b = builds.optJSONObject(i) ?: continue
            if (b.optInt("code") <= BuildConfig.VERSION_CODE) continue
            val items = b.optJSONArray("changes") ?: continue
            for (k in 0 until items.length()) items.optString(k).takeIf { it.isNotBlank() }?.let { lines.add(it) }
        }
        if (lines.isEmpty()) return ""
        val shown = lines.take(25)
        return "\n\nWhat's new:\n" + shown.joinToString("\n") { "• $it" } +
            (if (lines.size > shown.size) "\n…and ${lines.size - shown.size} more" else "")
    }

    private fun toast(c: Context, s: String) = Toast.makeText(c, s, Toast.LENGTH_LONG).show()
}

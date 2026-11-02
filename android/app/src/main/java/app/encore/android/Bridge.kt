package app.encore.android

import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import androidx.media3.common.util.UnstableApi
import org.json.JSONObject
import java.util.concurrent.Executors

/**
 * window.EncoreAndroid in the web page. Calls arrive on a WebView thread; anything touching
 * the player runs on the main thread.
 */
@UnstableApi
class Bridge(private val activity: MainActivity) {
    private val main = Handler(Looper.getMainLooper())
    private val io = Executors.newFixedThreadPool(2)

    /** Only Encore's own page may drive the player (not some other site that ends up in the WebView). */
    private fun trusted() = activity.pageTrusted

    private fun ui(f: () -> Unit) {
        if (!trusted()) return
        main.post { runCatching(f).onFailure { android.util.Log.w("Encore", "bridge", it) } }
    }

    @JavascriptInterface
    fun appVersion(): String = BuildConfig.VERSION_NAME

    /** OK on a text box (TV boxes): the keyboard for it. Moving onto a box doesn't (the page keeps it read-only
     *  until OK: web-shared/textlock.js). */
    @JavascriptInterface
    fun showKeyboard() = ui { activity.showKeyboard() }

    /** Running on a TV box: the page draws for a remote control (arrow keys, 10-foot size). */
    @JavascriptInterface
    fun isTV(): Boolean = activity.isTV

    /** Casting to another screen from this phone: what's on there (for the notification), or "null" when it ends. */
    @JavascriptInterface
    fun castState(json: String) = ui {
        val o = if (json == "null") null else JSONObject(json)
        PlaybackService.instance?.castState(o)
    }

    /** Chromecast (Chromecast.kt): the page's cast.js drives these; the answers come through window.__castNative. */
    @JavascriptInterface
    fun castAvailable(): Boolean = activity.chromecast.available()

    @JavascriptInterface
    fun castStart() = ui { activity.chromecast.start() }

    @JavascriptInterface
    fun castEnd() = ui { activity.chromecast.end() }

    @JavascriptInterface
    fun castLoad(json: String) = ui { activity.chromecast.load(json) }

    @JavascriptInterface
    fun castPlay() = ui { activity.chromecast.play() }

    @JavascriptInterface
    fun castPause() = ui { activity.chromecast.pause() }

    @JavascriptInterface
    fun castSeek(ms: Long) = ui { activity.chromecast.seek(ms) }

    @JavascriptInterface
    fun castVolume(v: Double) = ui { activity.chromecast.volume(v) }

    /** This app's signing certificate (package + SHA-256), for the server's /.well-known/assetlinks.json. */
    @JavascriptInterface
    fun appCert(): String = runCatching {
        val pm = activity.packageManager
        val sig = if (android.os.Build.VERSION.SDK_INT >= 28)
            pm.getPackageInfo(activity.packageName, android.content.pm.PackageManager.GET_SIGNING_CERTIFICATES).signingInfo?.apkContentsSigners?.firstOrNull()
        else @Suppress("DEPRECATION") pm.getPackageInfo(activity.packageName, android.content.pm.PackageManager.GET_SIGNATURES).signatures?.firstOrNull()
        val sha = java.security.MessageDigest.getInstance("SHA-256").digest(sig!!.toByteArray()).joinToString(":") { "%02X".format(it) }
        JSONObject().put("package", activity.packageName).put("sha256", sha).toString()
    }.getOrDefault("")

    /** Passkeys through Android's own sheet (passkey.js); the answer comes back through window.__passkeyDone. */
    @JavascriptInterface
    fun passkeyCreate(id: String, optionsJson: String) = ui { Passkeys.create(activity, optionsJson) { activity.passkeyDone(id, it) } }

    @JavascriptInterface
    fun passkeyGet(id: String, optionsJson: String) = ui { Passkeys.get(activity, optionsJson) { activity.passkeyDone(id, it) } }

    /** The app lock (AppLock.kt): offered when the phone has a screen lock. */
    @JavascriptInterface
    fun appLockSupported(): Boolean = activity.appLock.available()

    @JavascriptInterface
    fun appLock(): Boolean = activity.appLock.enabled()

    @JavascriptInterface
    fun setAppLock(on: Boolean) = ui { activity.appLock.set(on) }

    /** Play a new song (paused until play()), with the songs that follow it. */
    @JavascriptInterface
    fun setTrack(json: String) = ui { activity.player.setTrack(JSONObject(json)) }

    /** The songs after the current one changed (queue edited, shuffle, next song looked up…). */
    @JavascriptInterface
    fun setUpcoming(json: String) = ui { activity.player.setUpcoming(JSONObject(json)) }

    @JavascriptInterface
    fun play() = ui { activity.askNotificationsOnce(); activity.player.play() }

    @JavascriptInterface
    fun pause() = ui { activity.player.pause() }

    @JavascriptInterface
    fun seek(ms: Long) = ui { activity.player.seek(ms) }

    @JavascriptInterface
    fun setVolume(v: Float) = ui { activity.player.setVolume(v) }

    @JavascriptInterface
    fun setRepeatOne(on: Boolean) = ui { activity.player.setRepeatOne(on) }

    @JavascriptInterface
    fun stop() = ui { activity.player.stop() }

    /** What's playing (after the page reloads, it picks up from here). */
    @JavascriptInterface
    fun state(): String = if (trusted()) NativeEvents.snapshotNow() else "null"

    /** Save a song to this phone; answers with a "cached" message carrying `seq`. */
    @JavascriptInterface
    fun cacheTrack(seq: Int, url: String, track: String) {
        if (!trusted()) return
        io.execute {
            val msg = JSONObject().put("type", "cached").put("seq", seq)
            try {
                val size = OfflineCache.save(activity.applicationContext, url)
                runCatching { JSONObject(track) }.getOrNull()?.let { t ->
                    Prefs.setSaved(activity.applicationContext, t.optString("id"), t)
                }
                msg.put("ok", true).put("size", size)
            } catch (e: Exception) {
                msg.put("ok", false).put("error", e.message ?: "download failed")
            }
            main.post { activity.toPage(msg) }
        }
    }

    @JavascriptInterface
    fun uncacheTrack(url: String) {
        if (!trusted()) return
        io.execute {
            runCatching { OfflineCache.remove(activity.applicationContext, url) }
            val id = android.net.Uri.parse(url).lastPathSegment
            if (id != null) Prefs.setSaved(activity.applicationContext, id, null)
        }
    }

    @JavascriptInterface
    fun uncacheAll() {
        if (!trusted()) return
        io.execute {
            runCatching { OfflineCache.removeAll(activity.applicationContext) }
            Prefs.clearSaved(activity.applicationContext)
        }
    }

    @JavascriptInterface
    fun isCached(url: String): Boolean = trusted() && runCatching { OfflineCache.isCached(activity.applicationContext, url) }.getOrDefault(true)

    /** Account page → "check for updates". */
    @JavascriptInterface
    fun checkForUpdate() = ui { Updater.check(activity, manual = true) }

    /** The page's "Update" button (it showed what's new): straight to download and install. */
    @JavascriptInterface
    fun installUpdate() = ui { Updater.check(activity, manual = true, direct = true) }

    /** The visualizer is showing (true) or not; answers with "vizstate", then "viz" frames. */
    @JavascriptInterface
    fun visualizer(on: Boolean) = ui { activity.setVisualizer(on) }

    /** Account page → "Change server". */
    @JavascriptInterface
    fun changeServer() = ui { activity.showSetup(null) }
}

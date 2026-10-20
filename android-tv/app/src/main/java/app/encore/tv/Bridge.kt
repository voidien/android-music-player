package app.encore.tv

import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import androidx.media3.common.util.UnstableApi
import org.json.JSONObject

/**
 * window.EncoreTVAndroid in the web page (adapted from the Encore music app's Bridge).
 * Calls arrive on a WebView thread; anything touching the player runs on the main thread.
 */
@UnstableApi
class Bridge(private val activity: MainActivity) {
    private val main = Handler(Looper.getMainLooper())

    /** Only Encore TV's own page may drive the player (not some other site that ends up in the WebView). */
    private fun trusted() = activity.pageTrusted

    private fun ui(f: () -> Unit) {
        if (!trusted()) return
        main.post { runCatching(f).onFailure { android.util.Log.w("EncoreTV", "bridge", it) } }
    }

    @JavascriptInterface
    fun appVersion(): String = BuildConfig.VERSION_NAME

    /** A TV box (no touch screen): the page turns on remote-control navigation. */
    @JavascriptInterface
    fun isTV(): Boolean = activity.isTV

    /** Play a video: {id, kind, url, audio, title, channel, art, duration, startMs}. */
    @JavascriptInterface
    fun play(json: String) = ui { activity.player.play(JSONObject(json)) }

    @JavascriptInterface
    fun resume() = ui { activity.player.resume() }

    @JavascriptInterface
    fun pause() = ui { activity.player.pause() }

    @JavascriptInterface
    fun seek(ms: Long) = ui { activity.player.seek(ms) }

    @JavascriptInterface
    fun stop() = ui { activity.player.stop() }

    /** The watch page is open (show the picture above the page) or not (sound carries on). */
    @JavascriptInterface
    fun showVideo(on: Boolean) = ui { activity.showVideo(on) }

    @JavascriptInterface
    fun setQuality(height: Int) = ui { activity.player.setQuality(height) }

    @JavascriptInterface
    fun setAudioOnly(on: Boolean) = ui { activity.player.setAudioOnly(on) }

    /** What's playing (after the page reloads, it picks up from here). Read on the UI thread's last report. */
    @JavascriptInterface
    fun state(): String = if (trusted()) activity.lastSnapshot else "null"

    /** SponsorBlock: the current video's segments and what to do with each (see Sponsor), or "null". */
    @JavascriptInterface
    fun setSegments(json: String) = ui { Sponsor.set(if (json == "null") null else JSONObject(json)) }

    /** Account page → "check for updates". */
    @JavascriptInterface
    fun checkForUpdate() = ui { Updater.check(activity, manual = true) }

    /** Account page → "Change server". */
    @JavascriptInterface
    fun changeServer() = ui { activity.showSetup(null) }
}

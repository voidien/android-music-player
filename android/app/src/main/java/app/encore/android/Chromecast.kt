package app.encore.android

import android.app.Activity
import android.content.Context
import android.net.Uri
import com.google.android.gms.cast.MediaInfo
import com.google.android.gms.cast.MediaLoadRequestData
import com.google.android.gms.cast.MediaMetadata
import com.google.android.gms.cast.MediaSeekOptions
import com.google.android.gms.cast.MediaStatus
import com.google.android.gms.cast.framework.CastContext
import com.google.android.gms.cast.framework.CastSession
import com.google.android.gms.cast.framework.OptionsProvider
import com.google.android.gms.cast.framework.SessionManagerListener
import com.google.android.gms.cast.framework.SessionProvider
import com.google.android.gms.cast.framework.CastOptions
import com.google.android.gms.cast.framework.media.CastMediaOptions
import com.google.android.gms.cast.framework.media.RemoteMediaClient
import com.google.android.gms.common.ConnectionResult
import com.google.android.gms.common.GoogleApiAvailability
import com.google.android.gms.common.images.WebImage
import androidx.mediarouter.app.MediaRouteChooserDialog
import org.json.JSONObject

/** Chromecast's "Default Media Receiver" (Google's own: it plays an address, nothing to register). */
class CastOptionsProvider : OptionsProvider {
    override fun getCastOptions(context: Context): CastOptions =
        CastOptions.Builder()
            .setReceiverApplicationId(com.google.android.gms.cast.CastMediaControlIntent.DEFAULT_MEDIA_RECEIVER_APPLICATION_ID)
            .setCastMediaOptions(CastMediaOptions.Builder().setMediaSessionEnabled(false).setNotificationOptions(null).build())   // (the page shows the controls)
            .build()

    override fun getAdditionalSessionProviders(context: Context): List<SessionProvider>? = null
}

/**
 * Casting to a Chromecast for the page (cast.js): the device chooser, then the page sends an
 * address (a signed link from the server) and controls it; this tells the page where the
 * Chromecast is (once a second) and when the session starts and ends.
 */
class Chromecast(private val activity: Activity, private val js: (String) -> Unit) {
    private var ctx: CastContext? = null
    private var session: CastSession? = null
    private var client: RemoteMediaClient? = null

    /** Is there Google Play services to cast with? (Callable from any thread.) */
    fun available(): Boolean = runCatching {
        GoogleApiAvailability.getInstance().isGooglePlayServicesAvailable(activity) == ConnectionResult.SUCCESS
    }.getOrDefault(false)

    private fun send(o: JSONObject) = js("window.__castNative&&window.__castNative(${JSONObject.quote(o.toString())})")

    private val progress = RemoteMediaClient.ProgressListener { _, _ -> state() }
    private val callback = object : RemoteMediaClient.Callback() {
        override fun onStatusUpdated() = state()
        override fun onMetadataUpdated() = state()
    }

    private fun state() {
        val c = client ?: return
        val st = when (c.playerState) {
            MediaStatus.PLAYER_STATE_PLAYING -> "playing"
            MediaStatus.PLAYER_STATE_PAUSED -> "paused"
            MediaStatus.PLAYER_STATE_BUFFERING, MediaStatus.PLAYER_STATE_LOADING -> "buffering"
            else -> "idle"
        }
        val ended = c.playerState == MediaStatus.PLAYER_STATE_IDLE && c.idleReason == MediaStatus.IDLE_REASON_FINISHED
        send(JSONObject().put("type", "state").put("state", st).put("time", c.approximateStreamPosition / 1000.0)
            .put("duration", (c.streamDuration.takeIf { it > 0 } ?: 0L) / 1000.0).put("ended", ended)
            .put("volume", session?.volume ?: 1.0))
    }

    private val listener = object : SessionManagerListener<CastSession> {
        private fun began(s: CastSession) {
            session = s
            client = s.remoteMediaClient?.also { it.registerCallback(callback); it.addProgressListener(progress, 1000) }
            send(JSONObject().put("type", "session").put("name", s.castDevice?.friendlyName ?: "Chromecast"))
        }
        private fun over() {
            client?.let { it.unregisterCallback(callback); it.removeProgressListener(progress) }
            client = null; session = null
            send(JSONObject().put("type", "session").put("name", JSONObject.NULL))
        }
        override fun onSessionStarted(s: CastSession, id: String) = began(s)
        override fun onSessionResumed(s: CastSession, wasSuspended: Boolean) = began(s)
        override fun onSessionEnded(s: CastSession, error: Int) = over()
        override fun onSessionStarting(s: CastSession) {}
        override fun onSessionStartFailed(s: CastSession, error: Int) {
            send(JSONObject().put("type", "error").put("message", "Couldn't connect to the Chromecast"))
        }
        override fun onSessionEnding(s: CastSession) {}
        override fun onSessionResuming(s: CastSession, id: String) {}
        override fun onSessionResumeFailed(s: CastSession, error: Int) { over() }
        override fun onSessionSuspended(s: CastSession, reason: Int) {}
    }

    private fun context(): CastContext? {
        ctx?.let { return it }
        @Suppress("DEPRECATION")
        val c = runCatching { CastContext.getSharedInstance(activity) }.getOrNull() ?: return null
        c.sessionManager.addSessionManagerListener(listener, CastSession::class.java)
        ctx = c
        return c
    }

    /** The system's device chooser; the session arrives as an event. */
    fun start() {
        val c = context() ?: return send(JSONObject().put("type", "error").put("message", "Casting needs Google Play services"))
        val selector = c.mergedSelector ?: return send(JSONObject().put("type", "error").put("message", "No Chromecast search is available"))
        MediaRouteChooserDialog(activity).apply { routeSelector = selector }.show()
    }

    fun end() { ctx?.sessionManager?.endCurrentSession(true) }

    /** {url, mime, title, artist, album, image, duration (s), start (s), autoplay, video} */
    fun load(json: String) {
        val o = JSONObject(json)
        val c = client ?: return send(JSONObject().put("type", "error").put("message", "Not casting"))
        val md = MediaMetadata(if (o.optBoolean("video")) MediaMetadata.MEDIA_TYPE_MOVIE else MediaMetadata.MEDIA_TYPE_MUSIC_TRACK)
        md.putString(MediaMetadata.KEY_TITLE, o.optString("title"))
        if (o.optBoolean("video")) md.putString(MediaMetadata.KEY_SUBTITLE, o.optString("artist"))
        else { md.putString(MediaMetadata.KEY_ARTIST, o.optString("artist")); md.putString(MediaMetadata.KEY_ALBUM_TITLE, o.optString("album")) }
        o.optString("image").takeIf { it.startsWith("http") }?.let { md.addImage(WebImage(Uri.parse(it))) }
        val info = MediaInfo.Builder(o.getString("url")).setStreamType(MediaInfo.STREAM_TYPE_BUFFERED)
            .setContentType(o.optString("mime", "audio/mp4")).setMetadata(md)
            .apply { if (o.optDouble("duration", 0.0) > 0) setStreamDuration((o.getDouble("duration") * 1000).toLong()) }.build()
        val req = MediaLoadRequestData.Builder().setMediaInfo(info).setAutoplay(o.optBoolean("autoplay", true))
            .setCurrentTime((o.optDouble("start", 0.0) * 1000).toLong()).build()
        c.load(req).setResultCallback { r ->
            if (!r.status.isSuccess) send(JSONObject().put("type", "error").put("message", "The Chromecast couldn't play that (${r.status.statusMessage ?: r.status.statusCode})"))
        }
    }

    fun play() { client?.play() }
    fun pause() { client?.pause() }
    fun seek(ms: Long) { client?.seek(MediaSeekOptions.Builder().setPosition(ms).build()) }
    fun volume(v: Double) { session?.volume = v.coerceIn(0.0, 1.0) }
}

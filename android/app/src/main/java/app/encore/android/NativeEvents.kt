package app.encore.android

import android.os.Handler
import android.os.Looper
import app.encore.player.Page
import org.json.JSONObject

/**
 * Messages from the music player to the web page, while the app is open. The player lives
 * in PlaybackService; the page in MainActivity.
 */
object NativeEvents : Page {
    private val main = Handler(Looper.getMainLooper())

    @Volatile
    var listener: ((JSONObject) -> Unit)? = null

    val pageOpen get() = listener != null
    override val open get() = pageOpen

    override fun emit(msg: JSONObject) {
        main.post { listener?.invoke(msg) }
    }

    fun command(name: String, extra: JSONObject.() -> Unit = {}) =
        emit(JSONObject().put("type", "command").put("name", name).apply(extra))

    /** What's playing right now, readable from any thread (the page asks after a reload). */
    @Volatile
    var snapshot: JSONObject? = null
    @Volatile
    var snapshotAt = 0L

    fun snapshotNow(): String {
        val s = snapshot ?: return "null"
        val copy = JSONObject(s.toString())
        if (copy.optBoolean("playing")) {
            val pos = copy.optDouble("pos") + (System.currentTimeMillis() - snapshotAt) / 1000.0
            val dur = copy.optDouble("dur")
            copy.put("pos", if (dur > 0) minOf(pos, dur) else pos)
        }
        return copy.toString()
    }
}

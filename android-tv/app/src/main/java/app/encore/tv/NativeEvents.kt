package app.encore.tv

import android.os.Handler
import android.os.Looper
import app.encore.player.Page
import org.json.JSONObject

/**
 * Messages from the video player to the web page while the app is open (from the Encore
 * music app). The player lives in PlaybackService; the page in MainActivity.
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

    /** The player was stuck loading and started again (for the admin's Server stats). */
    fun stall(id: String?, why: String) = emit(JSONObject().put("type", "stall").put("id", id ?: "").put("why", why))
}

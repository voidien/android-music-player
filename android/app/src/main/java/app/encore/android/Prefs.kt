package app.encore.android

import android.content.Context
import org.json.JSONObject

/** The server address, and the songs saved on this phone (so Android Auto can list them). */
object Prefs {
    private fun sp(c: Context) = c.getSharedPreferences("encore", Context.MODE_PRIVATE)

    /** The app lock (AppLock.kt): off unless the person turned it on. */
    fun appLock(c: Context): Boolean = sp(c).getBoolean("appLock", false)

    fun setAppLock(c: Context, on: Boolean) = sp(c).edit().putBoolean("appLock", on).apply()

    /** Whether the notification permission was asked for already (MainActivity.askNotificationsOnce): once is enough. */
    fun askedNotifications(c: Context): Boolean = sp(c).getBoolean("askedNotifications", false)

    fun setAskedNotifications(c: Context) = sp(c).edit().putBoolean("askedNotifications", true).apply()

    fun server(c: Context): String? = sp(c).getString("server", null)

    fun setServer(c: Context, url: String?) = sp(c).edit().putString("server", url).apply()

    fun saved(c: Context): List<JSONObject> {
        val all = JSONObject(sp(c).getString("saved", "{}") ?: "{}")
        return all.keys().asSequence().mapNotNull { all.optJSONObject(it) }
            .sortedByDescending { it.optLong("_savedAt") }.toList()
    }

    @Synchronized
    fun setSaved(c: Context, id: String, track: JSONObject?) {
        val all = JSONObject(sp(c).getString("saved", "{}") ?: "{}")
        if (track == null) all.remove(id) else all.put(id, track.put("_savedAt", System.currentTimeMillis()))
        sp(c).edit().putString("saved", all.toString()).apply()
    }

    fun clearSaved(c: Context) = sp(c).edit().remove("saved").apply()

    /** What was last playing (PlaybackService): Play on headphones or in the car picks it up after the app was closed. */
    fun lastQueue(c: Context): JSONObject? = sp(c).getString("lastQueue", null)?.let { runCatching { JSONObject(it) }.getOrNull() }

    fun setLastQueue(c: Context, q: JSONObject?) = sp(c).edit().apply { if (q == null) remove("lastQueue") else putString("lastQueue", q.toString()) }.apply()
}

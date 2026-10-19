package app.encore.tv

import android.content.Context

/** The server address (from the Encore music app's Prefs). */
object Prefs {
    private fun sp(c: Context) = c.getSharedPreferences("encoretv", Context.MODE_PRIVATE)

    fun server(c: Context): String? = sp(c).getString("server", null)

    fun setServer(c: Context, url: String?) = sp(c).edit().putString("server", url).apply()
}

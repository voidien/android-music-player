package app.encore.tv

import android.content.Context

/** The server address (from the Encore music app's Prefs). */
object Prefs {
    private fun sp(c: Context) = c.getSharedPreferences("encoretv", Context.MODE_PRIVATE)

    fun server(c: Context): String? = sp(c).getString("server", null)

    fun setServer(c: Context, url: String?) = sp(c).edit().putString("server", url).apply()

    /** TV boxes: pause the video when the TV is switched off (Account page; on unless turned off). */
    fun pauseWhenTvOff(c: Context): Boolean = sp(c).getBoolean("pause_tv_off", true)

    fun setPauseWhenTvOff(c: Context, on: Boolean) = sp(c).edit().putBoolean("pause_tv_off", on).apply()
}

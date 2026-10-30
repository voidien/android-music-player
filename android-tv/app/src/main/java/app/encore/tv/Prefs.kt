package app.encore.tv

import android.content.Context

/** The server address (from the Encore music app's Prefs). */
object Prefs {
    private fun sp(c: Context) = c.getSharedPreferences("encoretv", Context.MODE_PRIVATE)

    /** The app lock (AppLock.kt): off unless the person turned it on. */
    fun appLock(c: Context): Boolean = sp(c).getBoolean("appLock", false)

    fun setAppLock(c: Context, on: Boolean) = sp(c).edit().putBoolean("appLock", on).apply()

    /** Whether the notification permission was asked for already (MainActivity.askNotificationsOnce): once is enough. */
    fun askedNotifications(c: Context): Boolean = sp(c).getBoolean("askedNotifications", false)

    fun setAskedNotifications(c: Context) = sp(c).edit().putBoolean("askedNotifications", true).apply()

    fun server(c: Context): String? = sp(c).getString("server", null)

    fun setServer(c: Context, url: String?) = sp(c).edit().putString("server", url).apply()

    /** TV boxes: pause the video when the TV is switched off (Account page; on unless turned off). */
    fun pauseWhenTvOff(c: Context): Boolean = sp(c).getBoolean("pause_tv_off", true)

    fun setPauseWhenTvOff(c: Context, on: Boolean) = sp(c).edit().putBoolean("pause_tv_off", on).apply()

    /** How much the player's controls darken the video: "off", "light" (the default) or "normal". */
    fun controlsDim(c: Context): String = sp(c).getString("controls_dim", "light") ?: "light"

    fun setControlsDim(c: Context, v: String) = sp(c).edit().putString("controls_dim", v).apply()

    /** How captions look (Account → Captions): the page's JSON, or "" (the defaults). */
    fun captionStyle(c: Context): String = sp(c).getString("caption_style", "") ?: ""

    fun setCaptionStyle(c: Context, v: String) = sp(c).edit().putString("caption_style", v).apply()

    /** The player's controls: "standard" (Media3's) or "big" (SmartTube-style, near the bar). */
    fun controlsStyle(c: Context): String = sp(c).getString("controls_style", "standard") ?: "standard"

    fun setControlsStyle(c: Context, v: String) = sp(c).edit().putString("controls_style", v).apply()
}

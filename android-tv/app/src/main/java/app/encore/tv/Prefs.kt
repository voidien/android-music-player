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

    /** Match the TV's frame rate (FrameRate.kt): "all" (YouTube too), "movies" (movies, shows and anime), "off". */
    fun frameRate(c: Context): String = sp(c).getString("frame_rate", "all")?.takeIf { it in listOf("all", "movies", "off") } ?: "all"

    fun setFrameRate(c: Context, v: String) = sp(c).edit().putString("frame_rate", v).apply()

    /** The audio's delay against the picture on this device (Sync), in ms: a receiver or Bluetooth that lags. */
    fun audioDelay(c: Context): Int = sp(c).getInt("audio_delay_ms", 0)

    fun setAudioDelay(c: Context, ms: Int) = sp(c).edit().putInt("audio_delay_ms", ms).apply()

    /** Alerts on this phone (Alerts.kt): on unless switched off in Account. */
    fun alerts(c: Context): Boolean = sp(c).getBoolean("alerts", true)

    fun setAlerts(c: Context, on: Boolean) = sp(c).edit().putBoolean("alerts", on).apply()

    /** Type with your phone: the notification to type into a box the TV opened, while controlling it (Account). */
    fun typeNotify(c: Context): Boolean = sp(c).getBoolean("typeNotify", true)

    fun setTypeNotify(c: Context, on: Boolean) = sp(c).edit().putBoolean("typeNotify", on).apply()

    fun askedAlerts(c: Context): Boolean = sp(c).getBoolean("askedAlerts", false)

    fun setAskedAlerts(c: Context) = sp(c).edit().putBoolean("askedAlerts", true).apply()

    /** The newest alert told here (the server's clock); 0: not checked yet on this phone. */
    fun alertsSince(c: Context): Double = sp(c).getString("alertsSince", null)?.toDoubleOrNull() ?: 0.0

    fun setAlertsSince(c: Context, at: Double) = sp(c).edit().putString("alertsSince", at.toString()).apply()

    /** Reminded Live TV programmes already told here (their keys, "prog:<channel>:<start>"). */
    fun remindTold(c: Context): Set<String> = sp(c).getStringSet("remindTold", emptySet()) ?: emptySet()

    fun setRemindTold(c: Context, keys: Set<String>) = sp(c).edit().putStringSet("remindTold", keys).apply()

    /** Get it ready (ReadyNotes): the versions shown as on their way here, and the ones told as done (the bell's
     *  "Ready on Real-Debrid" then isn't told again). */
    fun readyShowing(c: Context): Set<String> = sp(c).getStringSet("readyShowing", emptySet()) ?: emptySet()

    fun setReadyShowing(c: Context, h: Set<String>) = sp(c).edit().putStringSet("readyShowing", h).apply()

    fun readyTold(c: Context): Set<String> = sp(c).getStringSet("readyTold", emptySet()) ?: emptySet()

    fun setReadyTold(c: Context, h: Set<String>) = sp(c).edit().putStringSet("readyTold", h).apply()

    /** The push address this phone last handed to the server (PushNudges), and when. */
    fun pushEndpoint(c: Context): String? = sp(c).getString("pushEndpoint", null)

    fun setPushEndpoint(c: Context, ep: String?) = sp(c).edit().putString("pushEndpoint", ep).apply()

    /** Their kids' asks as notifications here (KidAsks): this profile has kids profiles. */
    fun kidAsks(c: Context): Boolean = sp(c).getBoolean("kidAsks", false)

    fun setKidAsks(c: Context, on: Boolean) = sp(c).edit().putBoolean("kidAsks", on).apply()

    /** The asks already told here (their ids). */
    fun kidAsksTold(c: Context): Set<String> = sp(c).getStringSet("kidAsksTold", emptySet()) ?: emptySet()

    fun setKidAsksTold(c: Context, ids: Set<String>) = sp(c).edit().putStringSet("kidAsksTold", ids).apply()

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

    /** This device's key for its settings kept on the server (Bridge.deviceKey): from Android's id for this app on this
     *  device, which a reinstall keeps (the same signing key), hashed so the server never sees the id itself. */
    fun deviceKey(c: Context): String {
        @Suppress("HardwareIds")
        val id = android.provider.Settings.Secure.getString(c.contentResolver, android.provider.Settings.Secure.ANDROID_ID)
        if (id.isNullOrBlank()) return ""
        val d = java.security.MessageDigest.getInstance("SHA-256").digest("encore-tv-device:$id".toByteArray())
        return d.take(16).joinToString("") { "%02x".format(it) }
    }

    /** The player's controls: "standard" (Media3's) or "big" (SmartTube-style, near the bar). */
    fun controlsStyle(c: Context): String = sp(c).getString("controls_style", "standard") ?: "standard"

    fun setControlsStyle(c: Context, v: String) = sp(c).edit().putString("controls_style", v).apply()
}

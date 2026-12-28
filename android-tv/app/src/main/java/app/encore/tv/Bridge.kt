package app.encore.tv

import android.os.Handler
import android.os.Looper
import android.view.KeyEvent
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

    /** The page's Share: Android's share sheet with {title, text} (a video's title and its link). */
    @JavascriptInterface
    fun share(json: String) = ui { activity.share(JSONObject(json)) }

    /** OK on a text box (TV boxes): the page made it writable; bring up the keyboard for it. Moving onto a box
     *  doesn't (the page keeps it read-only until then). */
    @JavascriptInterface
    fun showKeyboard() = ui { activity.showKeyboard() }

    /** The page has something Back should close first (the search suggestions): Back goes to it, not out of the app. */
    @JavascriptInterface
    fun backWanted(on: Boolean) { activity.pageWantsBack = on }

    /** What Back does on the page shown now: "home" (asks, then leaves the app), "tab" (goes Home), "" (back a page). */
    @JavascriptInterface
    fun setBack(kind: String) { if (trusted()) activity.backKind = if (kind == "home" || kind == "tab") kind else "" }

    /** Chromecast (Chromecast.kt): the page's cast.js drives these; the answers come through window.__castNative. */
    @JavascriptInterface
    fun castAvailable(): Boolean = activity.chromecast.available()

    @JavascriptInterface
    fun castStart() = ui { activity.chromecast.start() }

    @JavascriptInterface
    fun castEnd() = ui { activity.chromecast.end() }

    /** Disconnect this phone from the Chromecast without stopping what it plays. */
    @JavascriptInterface
    fun castLeave() = ui { activity.chromecast.leave() }

    @JavascriptInterface
    fun castLoad(json: String) = ui { activity.chromecast.load(json) }

    @JavascriptInterface
    fun castPlay() = ui { activity.chromecast.play() }

    @JavascriptInterface
    fun castPause() = ui { activity.chromecast.pause() }

    @JavascriptInterface
    fun castSeek(ms: Long) = ui { activity.chromecast.seek(ms) }

    /** One more video on the end of the Chromecast's queue (it moves on by itself, with the app closed). */
    @JavascriptInterface
    fun castQueueAdd(json: String) = ui { activity.chromecast.queueAdd(json) }

    /** The subtitles to show on the Chromecast: a track id from the link's captions, 0 for none. */
    @JavascriptInterface
    fun castCaptions(id: Int) = ui { activity.chromecast.captions(id.toLong()) }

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

    /** Alerts on this phone (Alerts.kt): new episodes and videos, about hourly, not at night. A TV box: never. */
    @JavascriptInterface
    fun alertsOn(): Boolean = !activity.isTV && Prefs.alerts(activity)

    /** Type with your phone (TypeNotify): the TV this phone controls opened a text box ({screen, label, kind, field,
     *  locked}), or "null" (it closed, or the remote's in front). */
    @JavascriptInterface
    fun typeRequest(json: String) = ui {
        if (activity.isTV) return@ui
        if (json == "null") TypeNotify.cancel(activity) else TypeNotify.show(activity, JSONObject(json))
    }

    @JavascriptInterface
    fun typeNotifyOn(): Boolean = !activity.isTV && Prefs.typeNotify(activity)

    @JavascriptInterface
    fun setTypeNotify(on: Boolean) = ui {
        Prefs.setTypeNotify(activity, on)
        if (on) activity.askNotificationsAgain() else TypeNotify.cancel(activity)
    }

    /** A reply typed (or a tap) while the page wasn't open: the page sends it once it's back. "" if none. */
    @JavascriptInterface
    fun takeTypeReply(): String = if (trusted()) TypeNotify.take() else ""

    /** Their kids' asks as notifications on this phone (KidAsks, every 15 minutes or so): the page says whether the
     *  profile has kids profiles. Switched on: the notification permission is asked for, if it's missing. */
    @JavascriptInterface
    fun setKidAsks(on: Boolean) = ui {
        if (activity.isTV) return@ui
        val was = Prefs.kidAsks(activity)
        Prefs.setKidAsks(activity, on)
        KidAsks.schedule(activity)
        if (on && !was) activity.askNotificationsAgain()
    }

    /** A Live TV reminder was set or taken off (the Guide): this phone looks now, so it knows when the next one starts. */
    @JavascriptInterface
    fun remindersChanged() = ui { if (!activity.isTV) Alerts.lookAt(activity, 0) }

    /**
     * The phone remote's arrows, OK and Back (the UI audit's Q8): pressed here as this TV's own remote would, into
     * whichever of this app's windows has the focus, so the page, the player and its menus' dialogs all take them.
     * Instrumentation waits for the press to land, so it runs on this bridge thread, never the UI thread. If it can't
     * (the focus is on another app's window), the press goes to the activity itself, but only while it's in front.
     */
    @JavascriptInterface
    fun remoteKey(name: String) {
        if (!trusted()) return
        val code = when (name) {
            "up" -> KeyEvent.KEYCODE_DPAD_UP
            "down" -> KeyEvent.KEYCODE_DPAD_DOWN
            "left" -> KeyEvent.KEYCODE_DPAD_LEFT
            "right" -> KeyEvent.KEYCODE_DPAD_RIGHT
            "ok" -> KeyEvent.KEYCODE_DPAD_CENTER
            "back" -> KeyEvent.KEYCODE_BACK
            else -> return
        }
        val sent = runCatching { android.app.Instrumentation().sendKeyDownUpSync(code) }
            .onFailure { android.util.Log.w("EncoreTV", "remote key", it) }.isSuccess
        if (!sent) ui {
            // (Android 13 and up, predictive back: a Back key sent to the activity no longer reaches its Back handling)
            if (code == KeyEvent.KEYCODE_BACK && android.os.Build.VERSION.SDK_INT >= 33) { if (activity.hasWindowFocus()) activity.handleBack() }
            else if (activity.hasWindowFocus()) {
                activity.dispatchKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
                activity.dispatchKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
            }
        }
    }

    /** The phone remote's Audio and Subtitles: the player's own menu for them, picked in with the remote's arrows. */
    @JavascriptInterface
    fun openTracks(kind: String) = ui {
        if (kind == "audio") activity.quality.tracks.openAudio() else activity.quality.tracks.openSubtitles()
    }

    /** One picked from the phone's list of them (the owner's pick, 2026-11-07): [index] as the page's "tracklist" had
     *  it; subtitles -1: off. */
    @JavascriptInterface
    fun pickTrack(kind: String, index: Int) = ui { activity.quality.tracks.pickFromPhone(kind, index) }

    @JavascriptInterface
    fun setAlerts(on: Boolean) = ui {
        Prefs.setAlerts(activity, on)
        Alerts.schedule(activity)
        if (on) activity.askNotificationsAgain()
    }

    /** A TV box (no touch screen): the page turns on remote-control navigation. */
    @JavascriptInterface
    fun isTV(): Boolean = activity.isTV

    /** Play a video: {id, kind, url, audio, title, channel, art, duration, startMs}. */
    @JavascriptInterface
    fun play(json: String) = ui {
        activity.askNotificationsOnce()
        val o = JSONObject(json)
        activity.player.play(o)
        activity.picture.set(o.optString("picture").ifEmpty { "fit" })   // (a movie's remembered picture size; videos: fit)
        activity.reattachVideo()   // a new video always gets the picture (see reattachVideo)
    }

    /** While the page looks up the next video: {id, art, title, step} shown over the player (LoadingCover), or "null". */
    @JavascriptInterface
    fun loading(json: String) = ui { activity.cover.set(if (json == "null") null else JSONObject(json)) }

    /** "Still watching?": how long since a button was pressed here (ms), whether the screen's off on purpose, and the
     *  question itself ({id, title}, or "null" to close it); the answer comes back as {type: "stillwatching", id, go}. */
    @JavascriptInterface
    fun idleMs(): Long = android.os.SystemClock.elapsedRealtime() - activity.lastInput

    @JavascriptInterface
    fun screenIsOff(): Boolean = activity.screenIsOff

    @JavascriptInterface
    fun askStillWatching(json: String) = ui { activity.askStillWatching(if (json == "null") null else JSONObject(json)) }

    /** Account → Match the TV's frame rate (TV boxes): "all", "movies" or "off"; "" where it doesn't apply (a phone). */
    @JavascriptInterface
    fun frameRate(): String = if (activity.isTV) Prefs.frameRate(activity) else ""

    @JavascriptInterface
    fun setFrameRate(v: String) = ui {
        if (v in listOf("all", "movies", "off")) {
            Prefs.setFrameRate(activity, v)
            if (v == "off") activity.frameRate.reset() else activity.frameRate.onTracks(activity.player.controller)
        }
    }

    /** The subtitle timing of what's playing (ms, positive: earlier), from the page's Audio & subtitles. */
    @JavascriptInterface
    fun setSubShift(ms: Int) { Sync.setSubsMs(ms) }

    /** The next one in a list or the queue, ahead of time: {after: the video now, item: what play() takes}, or "null".
     *  Out of sight, the app starts it itself when this one ends (PlayerLink.setNext). */
    @JavascriptInterface
    fun setNext(json: String) = ui { activity.player.setNext(if (json == "null") null else runCatching { JSONObject(json) }.getOrNull()) }

    /** Home's Continue watching, for the TV home screen's Play Next row (WatchNext.kt): only on TVs. */
    @JavascriptInterface
    fun setWatchNext(json: String) { if (trusted() && activity.isTV) WatchNext.set(activity, json) }

    /** One of the page's notes (its toast, the text only) for [ms]: shown over the video while the video fills the screen
     *  and the page is hidden (VideoNote). */
    @JavascriptInterface
    fun note(text: String, ms: Int) = ui { activity.showNote(text, ms) }

    /** Up next over the player: {id, title, sub, art, seconds}, or "null"; the answer comes back as {type: "upnext", id, go}. */
    @JavascriptInterface
    fun upNext(json: String) = ui { activity.upNext.set(if (json == "null") null else JSONObject(json)) }

    /** The sleep timer as the page keeps it ({mode, until}, or "null"): the player's Sleep timer list shows it. */
    @JavascriptInterface
    fun setSleep(json: String) = ui { activity.sleepState = if (json == "null") null else JSONObject(json) }

    /** The sleep timer ran out: the sound fades over [ms], it pauses, the screen goes black ({type: "sleep", done} back). */
    @JavascriptInterface
    fun sleepNow(ms: Long) = ui { activity.sleepNow(ms.coerceIn(0, 120_000)) }

    /** A press during the fade: the sound back as it was. */
    @JavascriptInterface
    fun sleepCancel() = ui { activity.player.cancelSleep() }

    /** Sound picked on the page (or its Account default): {id, sound: {mode, voice, bass, treble, even}}. */
    @JavascriptInterface
    fun setSound(json: String) = ui { Sound.fromPage(JSONObject(json)) }

    /** The video before, while the next one is looked up: its sound fades out, then it pauses. */
    @JavascriptInterface
    fun fadeOut(ms: Long) = ui { activity.player.fadeOut(ms.coerceIn(0, 5000)) }

    @JavascriptInterface
    fun resume() = ui { activity.player.resume() }

    @JavascriptInterface
    fun pause() = ui { activity.player.pause() }

    @JavascriptInterface
    fun seek(ms: Long) = ui { activity.player.seek(ms) }

    @JavascriptInterface
    fun stop() = ui { activity.cover.set(null); activity.player.stop(); activity.frameRate.reset() }

    /** The watch page is open (show the picture above the page) or not (sound carries on). */
    @JavascriptInterface
    fun showVideo(on: Boolean) = ui { activity.showVideo(on) }

    /** Browsing with a video playing: where the page's corner player shows it ({x, y, w, h, vw, vh} in the page's
     *  pixels), or "null": the video is drawn there, live. */
    @JavascriptInterface
    fun videoCorner(json: String) = ui { activity.setCorner(if (json == "null") null else JSONObject(json)) }

    @JavascriptInterface
    fun setQuality(height: Int) = ui { activity.player.setQuality(height) }

    /** This app has its own quality button on the player (the page drops its drop-down). */
    @JavascriptInterface
    fun qualityButton(): Boolean = true

    @JavascriptInterface
    fun setAudioOnly(on: Boolean) = ui { activity.player.setAudioOnly(on) }

    /** What's playing (after the page reloads, it picks up from here). Read on the UI thread's last report. */
    @JavascriptInterface
    fun state(): String = if (trusted()) activity.lastSnapshot else "null"

    /** SponsorBlock: the current video's segments and what to do with each (see Sponsor), or "null". */
    @JavascriptInterface
    fun setSegments(json: String) = ui { Sponsor.set(if (json == "null") null else JSONObject(json)) }

    /** What this device decodes in hardware, for ?caps= (see Decoders). */
    @JavascriptInterface
    fun decoders(): String = if (trusted()) Decoders.caps(activity) else ""

    /** The search box's mic button. */
    @JavascriptInterface
    fun voiceSearch() = ui { activity.voiceSearch() }

    /** Chapters and preview pictures of what's playing (for the time bar; SeekExtras). */
    @JavascriptInterface
    fun setVideoInfo(json: String) = ui {
        val o = JSONObject(json)
        activity.seek.set(o)
        activity.style.drawButtons()   // (the Chapters button: this video has some or not)
        activity.videoHdr = o.optJSONObject("hdr")
    }

    /** TV boxes: pause when the TV is switched off (Account page). */
    @JavascriptInterface
    fun pauseWhenTvOff(): Boolean = Prefs.pauseWhenTvOff(activity)

    @JavascriptInterface
    fun setPauseWhenTvOff(on: Boolean) = ui { Prefs.setPauseWhenTvOff(activity, on) }

    /** How much the player's controls darken the video (Account page): off, light, normal. */
    @JavascriptInterface
    fun controlsDim(): String = Prefs.controlsDim(activity)

    @JavascriptInterface
    fun setControlsDim(v: String) = ui {
        if (v in listOf("off", "light", "normal")) {
            Prefs.setControlsDim(activity, v)
            activity.applyDim()
        }
    }

    /** The player's controls: standard, or big (SmartTube-style) while the video fills the screen. */
    @JavascriptInterface
    fun controlsStyle(): String = Prefs.controlsStyle(activity)

    @JavascriptInterface
    fun setControlsStyle(v: String) = ui {
        if (v == "standard" || v == "big") {
            Prefs.setControlsStyle(activity, v)
            activity.applyControlsStyle()
        }
    }

    /** This device's settings kept on the server (the page's DeviceSettings): its key, which a reinstall keeps; "" if none. */
    @JavascriptInterface
    fun deviceKey(): String = if (trusted()) Prefs.deviceKey(activity) else ""

    /** The app's own settings on this device: {controls_style, controls_dim, frame_rate (TV boxes), pause_tv_off, audio_delay_ms}. */
    @JavascriptInterface
    fun deviceSettings(): String {
        if (!trusted()) return "{}"
        val o = JSONObject()
            .put("controls_style", Prefs.controlsStyle(activity))
            .put("controls_dim", Prefs.controlsDim(activity))
            .put("pause_tv_off", Prefs.pauseWhenTvOff(activity))
            .put("audio_delay_ms", Prefs.audioDelay(activity))
        if (activity.isTV) o.put("frame_rate", Prefs.frameRate(activity))
        return o.toString()
    }

    /** Put the app's own settings back (a reinstall, or a new box): each one checked as when it's picked in Account. */
    @JavascriptInterface
    fun setDeviceSettings(json: String) = ui {
        if (!trusted()) return@ui
        val o = runCatching { JSONObject(json) }.getOrNull() ?: return@ui
        o.optString("controls_style").takeIf { it == "standard" || it == "big" }?.let {
            Prefs.setControlsStyle(activity, it)
            activity.applyControlsStyle()
        }
        o.optString("controls_dim").takeIf { it in listOf("off", "light", "normal") }?.let {
            Prefs.setControlsDim(activity, it)
            activity.applyDim()
        }
        if (activity.isTV) o.optString("frame_rate").takeIf { it in listOf("all", "movies", "off") }?.let { Prefs.setFrameRate(activity, it) }
        (o.opt("pause_tv_off") as? Boolean)?.let { Prefs.setPauseWhenTvOff(activity, it) }
        (o.opt("audio_delay_ms") as? Int)?.let {
            val ms = it.coerceIn(-Sync.AUDIO_MAX_MS, Sync.AUDIO_MAX_MS)
            Prefs.setAudioDelay(activity, ms)
            Sync.setAudioMs(ms)
        }
    }

    /** What the big controls show about the video: {id, title, sub, liked, later, channel}. */
    @JavascriptInterface
    fun setVideoMeta(json: String) = ui { activity.style.meta(JSONObject(json)) }

    /** How captions look (Account → Captions): {pos, size, font, color, edge, edgeColor, bg, bgOpacity}. */
    @JavascriptInterface
    fun setCaptionStyle(json: String) = ui {
        val o = runCatching { JSONObject(json) }.getOrNull() ?: return@ui
        Prefs.setCaptionStyle(activity, o.toString())
        activity.captions.set(o)
    }

    /** Casting to a TV from this phone: what's on there (for the notification), or "null" when it ends. */
    @JavascriptInterface
    fun castState(json: String) = ui {
        val o = if (json == "null") null else JSONObject(json)
        PlaybackService.instance?.castState(o)
    }

    /** Casting: what this device is called (the phone's list of screens). */
    @JavascriptInterface
    fun deviceName(): String = listOf(android.os.Build.MANUFACTURER, android.os.Build.MODEL)
        .filter { it.isNotBlank() }.distinct().joinToString(" ").take(60).ifEmpty { "TV" }

    /** Casting: the media volume, 0-100, and setting it from the phone's remote (Android shows its volume bar). */
    @JavascriptInterface
    fun volume(): Int {
        if (!trusted()) return 0
        val am = activity.getSystemService(android.content.Context.AUDIO_SERVICE) as android.media.AudioManager
        val max = am.getStreamMaxVolume(android.media.AudioManager.STREAM_MUSIC).coerceAtLeast(1)
        return am.getStreamVolume(android.media.AudioManager.STREAM_MUSIC) * 100 / max
    }

    @JavascriptInterface
    fun setVolume(level: Int) = ui {
        val am = activity.getSystemService(android.content.Context.AUDIO_SERVICE) as android.media.AudioManager
        val max = am.getStreamMaxVolume(android.media.AudioManager.STREAM_MUSIC)
        am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, (level.coerceIn(0, 100) * max + 50) / 100, android.media.AudioManager.FLAG_SHOW_UI)
    }

    /** A phone with a TV's remote open (on) or closed: its volume keys change that TV's volume meanwhile, the page
     *  told of each press as {type: "volumekey", by: 1 | -1} (the owner's n1, 2026-12-18). */
    @JavascriptInterface
    fun remoteVolumeKeys(on: Boolean) = ui { activity.remoteVolume = on }

    /** The remote's Type box mic: the phone's speech prompt, the words back as {type: "heard", text}. */
    @JavascriptInterface
    fun listen(prompt: String) = ui { activity.listen(prompt) }

    /** Live TV in the app's player: the channels either side of the one playing, with now and next, over the video for
     *  a few seconds ({rows: [{id, number, name, now, next, here}]}, or "null"); a pick comes back as {type: "nearby", id}. */
    @JavascriptInterface
    fun nearby(json: String) = ui { activity.nearby.show(if (json == "null") null else runCatching { JSONObject(json) }.getOrNull()) }

    /** Account page → "check for updates". */
    @JavascriptInterface
    fun checkForUpdate() = ui { Updater.check(activity, manual = true) }

    /** TV: the page's panel sits to the right of the video (Comments): the video shrinks to what's left, its shape kept. */
    @JavascriptInterface
    fun overlaySide(on: Boolean) = ui { activity.setOverlaySide(on) }

    /** TV: the page's see-through chat over the video, on or off (only its chat shows; the remote stays the player's). */
    @JavascriptInterface
    fun chatOver(on: Boolean) = ui { activity.setChatOver(on) }

    /** Phones: the remote's full-screen chat, popped out into a small window. */
    @JavascriptInterface
    fun popChat() = ui { activity.popChat() }

    /** TV: the page closed its panel over the video (a video picked, Up at the top, the channel opened). */
    @JavascriptInterface
    fun closeOverlay() = ui { activity.closeOverlay(fromPage = true) }

    /** The page's "Update" button (it showed what's new): straight to download and install. */
    @JavascriptInterface
    fun installUpdate() = ui { Updater.check(activity, manual = true, direct = true) }

    /** Account page → "Change server". */
    @JavascriptInterface
    fun changeServer() = ui { activity.showSetup(null) }
}

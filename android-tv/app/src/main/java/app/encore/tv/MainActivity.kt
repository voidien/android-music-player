package app.encore.tv

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.DownloadManager
import android.app.PictureInPictureParams
import android.app.UiModeManager
import android.content.DialogInterface
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.text.InputType
import android.util.Rational
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.webkit.CookieManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.URLUtil
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Encore TV's screens are the server's own page (Encore TV's address, in a WebView), like the Encore music
 * app; the video plays in PlaybackService and shows in a native view above the page.
 * On TV boxes, and on phones turned sideways, the video fills the screen.
 */
@UnstableApi
class MainActivity : Activity() {
    lateinit var player: PlayerLink

    /** The page's origin is the Encore server's (set on the UI thread, read by Bridge on WebView threads). */
    @Volatile
    var pageTrusted = false

    /** The last state sent to the page, for Bridge.state() after a reload. */
    @Volatile
    var lastSnapshot = "null"

    private lateinit var root: FrameLayout
    private lateinit var column: LinearLayout
    private lateinit var video: PlayerView
    private lateinit var gestures: VideoGestures
    lateinit var seek: SeekExtras
    private lateinit var skipButton: TextView
    private var offer: Sponsor.Offer? = null
    private var web: WebView? = null

    /** The fingerprint / face / screen-lock cover (Account → App lock); not on a TV box. */
    lateinit var appLock: AppLock

    /** Casting to a Chromecast (the page's Cast button). */
    val chromecast by lazy { Chromecast(this) { web?.evaluateJavascript(it, null) } }
    private var videoShown = false
    /** This video's HDR from the page: {available, on} (the player gear's HDR switch). */
    var videoHdr: JSONObject? = null

    /** TV: the page's panel over the playing video (Down while watching; Back or Up closes it). */
    private var overlayShown = false
    private var playHeld = false   // browsing: Play/Pause held went to the corner player (its key up doesn't pause)

    /** The page wants the Back key first (its search suggestions are open): set by the page, cleared on each page load. */
    @Volatile
    var pageWantsBack = false
        set(v) { field = v; refreshBack() }
    val isTV by lazy { (getSystemService(UI_MODE_SERVICE) as UiModeManager).currentModeType == Configuration.UI_MODE_TYPE_TELEVISION }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#0F0F10")) }
        setContentView(root)
        appLock = AppLock(this, root, !isTV) { web?.evaluateJavascript(it, null) }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime() or WindowInsetsCompat.Type.displayCutout())
            if (fullscreen()) v.setPadding(0, 0, 0, 0) else v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        video = PlayerView(this).apply {
            setBackgroundColor(Color.BLACK)
            visibility = View.GONE
            isFocusable = true
            setShowNextButton(true)
            setShowPreviousButton(true)
            // by what's on screen (the phone may have been turned by hand): full screen -> upright, and back
            // (Media3 calls this also when the app sets the button's state: that's not a press)
        }
        // phones and tablets only: a TV always shows the video full screen (no listener: no button)
        if (!isTV) video.setFullscreenButtonClickListener { _ -> if (!settingFullButton) toggleFullscreen() }
        gestures = VideoGestures(this, video, { player.controller }, ::fullscreen)
        seek = SeekExtras(this, video) { player.controller }
        // on a TV the controls open on the timeline (Media3 starts on play/pause)
        if (isTV) video.setControllerVisibilityListener(PlayerView.ControllerVisibilityListener { v ->
            if (v == View.VISIBLE && overlayShown) {   // (pausing brings the controls up by itself: not over the page's panel)
                video.post { video.hideController(); web?.requestFocus() }
            } else if (v == View.VISIBLE) video.post {
                val bar = video.findViewById<View>(androidx.media3.ui.R.id.exo_progress)
                if (!fromPanel && videoShown && !overlayShown && bar != null && bar.isShown && bar.isFocusable && !inside(currentFocus, bar)) bar.requestFocus()
            }
        })
        quality = QualityMenu(this, video) { player.controller }
        style = ControlsStyle(this, video)
        picture = PictureSize(this, video)
        captions = CaptionLook(this, video)
        cover = LoadingCover(this, video)
        upNext = UpNextCard(this, video)
        nearby = NearbyCard(this, video)
        note = VideoNote(this, video)
        Sound.onChange = { if (::style.isInitialized) style.drawButtons() }
        captions.set(Prefs.captionStyle(this).takeIf { it.isNotEmpty() }?.let { runCatching { JSONObject(it) }.getOrNull() })
        applyDim()
        sponsorViews()
        column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        column.addView(video, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0))
        player = PlayerLink(this) { toPage(it) }
        player.onTracks = { hdrBrightness(); frameRate.onTracks(player.controller) }
        player.onReady = { c ->
            video.player = c
            c.addListener(object : Player.Listener {
                override fun onIsPlayingChanged(isPlaying: Boolean) = keepAwake()
                // its sound tracks and subtitles, for the phone remote's lists (the page passes them on: Bridge.pickTrack)
                override fun onTracksChanged(tracks: androidx.media3.common.Tracks) = tellTracks(c)
                override fun onTrackSelectionParametersChanged(parameters: androidx.media3.common.TrackSelectionParameters) = tellTracks(c)
            })
            c.addListener(captions.listener)
            c.addListener(cover.listener)
        }
        player.connect()
        NativeEvents.listener = { toPage(it) }
        val server = Prefs.server(this)
        if (server == null) showSetup(null) else showWeb(server)
    }

    var started = false   // (on screen: FrameRate switches the TV's mode only then)
        private set

    override fun onStart() {
        super.onStart()
        started = true
        player.hidden = false
        reattachVideo()   // (setting the same player again would do nothing: the surface wouldn't be set again)
        appLock.onStart()
        if (::player.isInitialized) frameRate.onTracks(player.controller)   // (back in Encore while a film plays: its rate again)
    }

    /** Out of sight (and not in picture-in-picture): sound only, so no video is downloaded for nothing. */
    override fun onStop() {
        started = false
        frameRate.reset()   // (the TV's own refresh rate back: Encore isn't showing)
        appLock.onStop()
        if (Build.VERSION.SDK_INT < 26 || !isInPictureInPictureMode) {
            player.hidden = true
            video.player = null
        }
        super.onStop()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == STORAGE_PERMISSION) storageAnswer(grantResults)
    }

    override fun onPause() {
        super.onPause()
        CookieManager.getInstance().flush()
        ReadyNotes.look(this, 5)   // (a version just asked for here: on its way, shown once the app is put away)
    }

    /** Android's share sheet for what the page shares (not offering Encore TV itself, which also takes shared links). */
    fun share(o: JSONObject) {
        val text = o.optString("text").take(2000)
        if (text.isEmpty()) return
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, text)
            o.optString("title").takeIf { it.isNotEmpty() }?.let { putExtra(Intent.EXTRA_SUBJECT, it.take(200)) }
        }
        val chooser = Intent.createChooser(send, "Share").apply {
            putExtra(Intent.EXTRA_EXCLUDE_COMPONENTS, arrayOf(android.content.ComponentName(this@MainActivity, MainActivity::class.java)))
        }
        startActivity(chooser)
    }

    // ---- a YouTube link another app hands over (tapped in a browser or Discord, or Share): the page opens it (#/open)
    private fun linkIn(i: Intent?): String? {
        if (i == null || i.getBooleanExtra("encore.link.done", false)) return null
        if ((i.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return null   // (reopened from Recents: not again)
        val text = when (i.action) {
            Intent.ACTION_VIEW -> i.dataString
            Intent.ACTION_SEND -> i.getStringExtra(Intent.EXTRA_TEXT)
            else -> null
        } ?: return null
        i.putExtra("encore.link.done", true)   // (a turn of the screen recreates the activity with the same intent)
        return Regex("https?://[^\\s<>\"']+").find(text)?.value?.trimEnd(')', '.', ',', ';', '!', '?')
    }

    /** Opened from the typing notification (TypeNotify): once. */
    private fun typeOpen(i: Intent?): Boolean {
        if (i == null || i.getStringExtra("encore.type") != "open") return false
        i.removeExtra("encore.type")
        return true
    }

    /** The box's voice search (WEB_SEARCH): the remote's mic key when Google's Assistant is off, from anywhere on the
     *  box. Once per intent. Words already heard come as its query; else Encore's own prompt listens. */
    private fun voiceIn(i: Intent?): Boolean {
        if (i == null || i.action != android.speech.RecognizerIntent.ACTION_WEB_SEARCH) return false
        if (i.getBooleanExtra("encore.voice.done", false)) return false
        if ((i.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return false   // (reopened from Recents: not again)
        i.putExtra("encore.voice.done", true)
        val heard = i.getStringExtra(android.app.SearchManager.QUERY)?.trim()
        if (!heard.isNullOrEmpty()) searchFor(heard) else window.decorView.post { voiceSearch() }
        return true
    }

    private fun startUrl(server: String): String {
        if (typeOpen(intent)) TypeNotify.pending = JSONObject().put("type", "typeopen")   // (the page takes it once it's back)
        voiceIn(intent)
        val link = linkIn(intent) ?: return "$server/"
        if (ownSite(link, server)) return link   // an Encore link (what Share makes): the page opens at it as it is
        return server.trimEnd('/') + "/#/open?u=" + Uri.encode(link)
    }

    /** A link to this server's own site. */
    private fun ownSite(link: String, server: String): Boolean {
        val u = Uri.parse(link)
        val s = Uri.parse(server)
        return u.scheme == s.scheme && u.authority.equals(s.authority, ignoreCase = true)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (typeOpen(intent)) { toPage(JSONObject().put("type", "typeopen")); return }   // (the typing notification: the remote)
        if (voiceIn(intent)) return   // (the remote's mic key)
        val link = linkIn(intent) ?: return
        val server = Prefs.server(this)
        if (server != null && ownSite(link, server)) { web?.loadUrl(link); return }
        web?.evaluateJavascript("location.hash = '#/open?u=' + encodeURIComponent(" + JSONObject.quote(link) + ")", null)
    }

    override fun onResume() {
        refreshBack()
        super.onResume()
        if (web != null) Updater.maybeCheck(this)
        if (web != null && !isTV) PushNudges.handSoon(this)   // (the profile may have changed: the nudges follow it)
        // auto-rotate was turned on meanwhile: a turn the button held goes back to following the phone
        if (!isTV && turning == null && autoRotate() && requestedOrientation != ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED) {
            requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }

    override fun onDestroy() {
        turning?.disable()
        if (NativeEvents.listener != null) NativeEvents.listener = null
        Sponsor.ui = null
        Sponsor.onSegments = null
        seek.release()
        // not video.player = null: that tells the player to clear "the" video surface, which by now
        // can be a newer copy of this screen's (the picture went black until the app was closed)
        player.release()
        web?.destroy()
        super.onDestroy()
    }

    // ---------------------------------------------------------------- the video view
    /** SponsorBlock: the Skip / Jump to highlight / Undo button over the video, and marks on the time bar. */
    private fun sponsorViews() {
        val dp = { n: Int -> TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), resources.displayMetrics).toInt() }
        skipButton = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 15f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            setPadding(dp(16), dp(9), dp(16), dp(9))
            background = android.graphics.drawable.GradientDrawable().apply {
                cornerRadius = dp(20).toFloat()
                setColor(0xCC000000.toInt())
                setStroke(dp(1), 0x66FFFFFF)
            }
            visibility = View.GONE
            setOnClickListener { pressOffer() }
        }
        video.overlayFrameLayout?.addView(
            skipButton,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.END)
                .apply { setMargins(0, 0, dp(16), dp(72)) },
        )
        Sponsor.ui = { o ->
            offer = o
            skipButton.visibility = if (o == null) View.GONE else View.VISIBLE
            if (o != null) skipButton.text = if (o.undo) o.text else "${o.text}  ›" + (if (isTV) "  (OK)" else "")
        }
        Sponsor.onSegments = { seek.redraw() }   // drawn as ranges on the time bar (SeekExtras)
    }

    private fun pressOffer() {
        val o = offer ?: return
        player.controller?.let { Sponsor.act(o, it) }
    }

    /** TV remote: while a Skip / Undo button shows (and the controls don't), OK presses it. */
    /** How much the player's controls darken the video (Account page; "light" unless changed). */
    fun applyDim() {
        val a = when (Prefs.controlsDim(this)) { "off" -> 0; "normal" -> 0x99; else -> 0x38 }
        val bg = video.findViewById<View>(androidx.media3.ui.R.id.exo_controls_background) ?: return
        // the big controls darken from the bottom up (where they are), a little more there
        bg.background = style.dimDrawable(if (style.big) minOf(255, a * 2 + (if (a > 0) 0x20 else 0)) else a)
    }

    lateinit var style: ControlsStyle
    lateinit var picture: PictureSize
    lateinit var quality: QualityMenu
    val soundMenu by lazy { SoundMenu(this) }

    /** The picture size changed (the controls' button shows it). */
    fun pictureChanged() { if (::style.isInitialized) style.drawButtons() }
    /** The picture size now ("fit" before the player's set up). */
    val pictureMode get() = if (::picture.isInitialized) picture.mode else "fit"
    lateinit var captions: CaptionLook
    lateinit var cover: LoadingCover
    lateinit var upNext: UpNextCard
    lateinit var nearby: NearbyCard
    /** The page has a TV's remote open (a phone): the volume keys go to that TV (dispatchKeyEvent). */
    @Volatile var remoteVolume = false
    private var note: VideoNote? = null

    /** One of the page's notes: over the video while the video fills the screen and the page is hidden (not in the
     *  little window: too small). Shown with the page, the page's own note is there. */
    fun showNote(msg: String, ms: Int) {
        if (videoShown && (web?.visibility == View.GONE || chatOver) && !inPip() && msg.isNotBlank()) note?.show(msg, ms)
    }
    val frameRate by lazy { FrameRate(this) }

    /** The sleep timer, as the page has it (it keeps the time): {mode: "end" | "time", until: ms since 1970}, or null. */
    @Volatile var sleepState: JSONObject? = null

    fun sleepLabel(): String {
        val s = sleepState ?: return "Sleep timer"
        if (s.optString("mode") == "end") return "Sleep timer: at the end of this one"
        val min = ((s.optLong("until") - System.currentTimeMillis()) / 60000.0).let { kotlin.math.ceil(it).toLong() }.coerceAtLeast(0)
        return "Sleep timer: $min min left"
    }

    /** The player's Sleep timer list; the page sets it (and the phone sees it). */
    fun sleepMenu() {
        // (a video with chapters: the end of the one playing too, the owner's n1; the page counts it as a time)
        val chapterMs = seek.chapterLeftMs()
        val choices = listOfNotNull("off" to "Off", "end" to "At the end of this episode or video",
            if (chapterMs > 0) "chapter" to "At the end of this chapter" else null, "15" to "15 minutes", "30" to "30 minutes",
            "60" to "1 hour", "90" to "1 hour 30 minutes")
        val cur = sleepState?.let { if (it.optString("mode") == "end") "end" else null }
        val d = MaterialAlertDialogBuilder(this)
            .setTitle(sleepLabel() + "\nThe sound fades out, the video pauses and the screen goes black. Any button brings it back.")
            .setItems(choices.map { (k, name) -> if (k == cur || (k == "off" && sleepState == null)) "$name  ✓" else name }.toTypedArray()) { _, which ->
                toPage(JSONObject().put("type", "sleep").put("value", choices[which].first).also {
                    if (choices[which].first == "chapter") it.put("leftMs", seek.chapterLeftMs())
                })
            }
            .show()
        d.listView?.requestFocus()
    }

    /** The sleep timer's end (from the page): the sound fades over [ms], it pauses, and the screen goes black. */
    fun sleepNow(ms: Long) {
        upNext.set(null)
        player.sleep(ms) {
            screenOff(true, "Sleep timer · press any button to turn the screen back on")
            toPage(JSONObject().put("type", "sleep").put("done", true))
        }
    }

    /** CC → Caption style…: the page's style settings (over the video on a TV; below it on a phone). */
    fun openCaptionStyle() {
        if (isTV) openOverlay() else if (!pageShown) toggleFullscreen()
        toPage(JSONObject().put("type", "command").put("name", "action").put("what", "ccstyle"))
    }

    /** The player's Wrong episode?: the page's "which episode was it?" (over the video on a TV; below it on a phone, out
     *  of full screen first, like Caption style…). */
    fun openWrongEpisode() {
        if (isTV) openOverlay() else if (!pageShown) toggleFullscreen()
        toPage(JSONObject().put("type", "command").put("name", "action").put("what", "wrongep"))
    }

    /** The page is on screen too (not a video filling a phone held sideways). */
    val pageShown get() = isTV || !fullscreen()

    fun applyControlsStyle() = style.apply(fullscreen() && Prefs.controlsStyle(this) == "big")

    private fun inside(v: View?, parent: View?): Boolean {
        var p: View? = v
        while (p != null && parent != null) {
            if (p === parent) return true
            p = p.parent as? View
        }
        return false
    }

    private var holdSent = false
    private var holdDown = false   // (↓ that moved the focus: its key-up doesn't open Up next too)

    /** Phones: the page is showing only a Twitch stream's chat (the remote's full screen): this screen, in a small
     *  upright window over other apps. */
    private var chatPip = false

    fun popChat() {
        if (isTV || !canPip() || videoShown) return
        chatPip = true
        runCatching { enterPictureInPictureMode(PictureInPictureParams.Builder().setAspectRatio(Rational(9, 16)).build()) }
            .onFailure {
                chatPip = false
                Toast.makeText(this, "This device doesn't do picture-in-picture", Toast.LENGTH_SHORT).show()
            }
    }

    /** Picture-in-picture: phones, and the TV boxes that have it. */
    fun canPip() = Build.VERSION.SDK_INT >= 26 && packageManager.hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE)

    fun enterPip() {
        if (!canPip() || !videoShown) return
        runCatching { enterPictureInPictureMode(PictureInPictureParams.Builder().setAspectRatio(Rational(16, 9)).build()) }
            .onFailure { Toast.makeText(this, "This device doesn't do picture-in-picture", Toast.LENGTH_SHORT).show() }
    }

    /** Screen off: black over everything while the sound plays on; any button or a tap brings it back. */
    private var blackout: View? = null
    /** (The page asks: "Still watching?" never comes while the screen's off on purpose.) */
    @Volatile var screenIsOff = false
        private set
    /** When a button was last pressed or the screen touched (the page's "Still watching?" counts from it). */
    @Volatile var lastInput = android.os.SystemClock.elapsedRealtime()
        private set

    override fun dispatchTouchEvent(ev: android.view.MotionEvent): Boolean {
        if (ev.actionMasked == android.view.MotionEvent.ACTION_DOWN) lastInput = android.os.SystemClock.elapsedRealtime()
        return super.dispatchTouchEvent(ev)
    }

    /** The page: episodes have played on by themselves for a while. Keep watching (the next one starts) or Stop. */
    private var stillDialog: AlertDialog? = null
    fun askStillWatching(o: JSONObject?) {
        stillDialog?.dismiss()
        stillDialog = null
        if (o == null) return
        val id = o.optString("id")
        var answered = false
        fun reply(go: Boolean) {
            if (answered) return
            answered = true
            toPage(JSONObject().put("type", "stillwatching").put("id", id).put("go", go))
        }
        val d = MaterialAlertDialogBuilder(this)
            .setTitle("Still watching?")
            .setMessage(o.optString("title").ifEmpty { "This one" } + " has finished. The next one starts when you say so.")
            .setPositiveButton("Keep watching") { _, _ -> reply(true) }
            .setNegativeButton("Stop") { _, _ -> reply(false) }
            .setOnDismissListener { reply(false); stillDialog = null }
            .show()
        d.getButton(DialogInterface.BUTTON_POSITIVE)?.requestFocus()
        stillDialog = d
    }

    fun screenOff(on: Boolean, note: String = "Screen off · press any button to turn it back on") {
        if (on && blackout == null) {
            val hint = TextView(this).apply {
                text = note
                setTextColor(Color.parseColor("#66FFFFFF")); textSize = 16f; gravity = Gravity.CENTER
            }
            val v = FrameLayout(this).apply {
                setBackgroundColor(Color.BLACK)
                isClickable = true
                setOnClickListener { screenOff(false) }
                addView(hint, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
            }
            hint.animate().alpha(0f).setStartDelay(3000).setDuration(800).start()
            video.hideController()
            root.addView(v, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
            blackout = v
            refreshBack()
            screenIsOff = true
        } else if (!on) {
            blackout?.let { root.removeView(it) }
            blackout = null
            refreshBack()
            screenIsOff = false
        }
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (event.action == KeyEvent.ACTION_DOWN) lastInput = android.os.SystemClock.elapsedRealtime()
        // a phone with the remote of a TV open (the page says so: Bridge.remoteVolumeKeys): its volume keys are the TV's
        // (the owner's n1, 2026-12-18); the page sends the TV a step for each press, held ones too
        if (remoteVolume && !isTV && (event.keyCode == KeyEvent.KEYCODE_VOLUME_UP || event.keyCode == KeyEvent.KEYCODE_VOLUME_DOWN)) {
            if (event.action == KeyEvent.ACTION_DOWN)
                toPage(JSONObject().put("type", "volumekey").put("by", if (event.keyCode == KeyEvent.KEYCODE_VOLUME_UP) 1 else -1)
                    .put("repeat", event.repeatCount))
            return true
        }
        if (nearby.onKey(event)) return true   // (Live TV's channels either side, after CH+ or CH−)
        // browsing the page: the keys are the page's. If something took the focus off it (the player's controls can,
        // when a pause brings them up), give it back, or the arrows move nothing and only Back works
        if (isTV && !videoShown && !overlayShown && !appLock.covering()) web?.let { w -> if (w.isShown && currentFocus !== w) w.requestFocus() }
        if (captions.onKey(event)) return true   // moving the captions (CC → Move captions)
        if (blackout == null && upNext.onKey(event)) return true   // (Up next's card: Back is Cancel)
        if (blackout != null && event.keyCode != KeyEvent.KEYCODE_VOLUME_UP && event.keyCode != KeyEvent.KEYCODE_VOLUME_DOWN &&
            event.keyCode != KeyEvent.KEYCODE_VOLUME_MUTE) {
            if (event.action == KeyEvent.ACTION_UP) screenOff(false)
            return true
        }
        // the remote's play/pause key while the page's panel is up (comments, Up next...): it pauses or plays the
        // video, and doesn't bring up the controls or take the focus off the panel
        if (isTV && videoShown && overlayShown && (event.keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE ||
                event.keyCode == KeyEvent.KEYCODE_MEDIA_PLAY || event.keyCode == KeyEvent.KEYCODE_MEDIA_PAUSE)) {
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) player.controller?.let {
                when (event.keyCode) {
                    KeyEvent.KEYCODE_MEDIA_PLAY -> it.play()
                    KeyEvent.KEYCODE_MEDIA_PAUSE -> it.pause()
                    else -> if (it.playWhenReady) it.pause() else it.play()
                }
            }
            return true
        }
        // the same with the video full screen and its controls hidden, or while you browse with it playing in the
        // background: pause or play, and a word on screen (pausing would otherwise bring the player's controls up,
        // and the focus with them, and the arrows would have nothing to move)
        val browsing = !videoShown && player.controller?.currentMediaItem != null
        // Browsing, Play/Pause held: the page's corner player (back to the video, pause, next, stop); pressed: on key up
        if (isTV && browsing && !overlayShown && event.keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE) {
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) playHeld = false
            else if (event.action == KeyEvent.ACTION_DOWN && !playHeld) {
                playHeld = true
                toPage(JSONObject().put("type", "command").put("name", "dock"))
            } else if (event.action == KeyEvent.ACTION_UP && !playHeld) player.controller?.let {
                val play = !it.playWhenReady
                if (play) it.play() else it.pause()
                Toast.makeText(this, if (play) "Playing (hold Play/Pause for the corner player)" else "Paused (hold Play/Pause for the corner player)", Toast.LENGTH_SHORT).show()
            }
            return true
        }
        if (isTV && !overlayShown && (browsing || (videoShown && fullscreen() && !video.isControllerFullyVisible)) && (event.keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE ||
                event.keyCode == KeyEvent.KEYCODE_MEDIA_PLAY || event.keyCode == KeyEvent.KEYCODE_MEDIA_PAUSE)) {
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) player.controller?.let {
                val play = when (event.keyCode) {
                    KeyEvent.KEYCODE_MEDIA_PLAY -> true
                    KeyEvent.KEYCODE_MEDIA_PAUSE -> false
                    else -> !it.playWhenReady
                }
                video.setControllerAutoShow(false)
                if (play) it.play() else it.pause()
                video.postDelayed({ video.setControllerAutoShow(!overlayShown) }, 600)
                Toast.makeText(this, if (play) "Playing" else "Paused", Toast.LENGTH_SHORT).show()
            }
            return true
        }
        val ok = event.keyCode == KeyEvent.KEYCODE_DPAD_CENTER || event.keyCode == KeyEvent.KEYCODE_ENTER || event.keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER
        // A Live TV channel full screen, the controls hidden: Up is the next channel and Down the one before, as CH+
        // and CH− (the owner, 2026-12-18: their remote's channel keys seek). OK still brings up the controls; inside
        // them the arrows move as before. One step a press (held, it doesn't race through the list).
        if (isTV && videoShown && !overlayShown && fullscreen() && !video.isControllerFullyVisible && style.liveChannel &&
            (event.keyCode == KeyEvent.KEYCODE_DPAD_UP || event.keyCode == KeyEvent.KEYCODE_DPAD_DOWN)) {
            if (event.action == KeyEvent.ACTION_UP) {
                nearby.browse = false
                NativeEvents.command(if (event.keyCode == KeyEvent.KEYCODE_DPAD_UP) "next" else "previous")
            }
            return true
        }
        // CH+ and CH− on a Live TV channel whatever is on screen: with its controls up too (they come up when a channel
        // fails to start, and the box test lost a press there, solo 9). With the controls hidden SeekExtras has them.
        if (isTV && videoShown && !overlayShown && style.liveChannel && video.isControllerFullyVisible &&
            (event.keyCode == KeyEvent.KEYCODE_CHANNEL_UP || event.keyCode == KeyEvent.KEYCODE_CHANNEL_DOWN)) {
            if (event.action == KeyEvent.ACTION_UP) {
                nearby.browse = false
                NativeEvents.command(if (event.keyCode == KeyEvent.KEYCODE_CHANNEL_UP) "next" else "previous")
            }
            return true
        }
        // TV, while the video plays, like YouTube's app: Down shows the controls; Down goes on through
        // them (play buttons, seek bar, the settings button's row); Down from that bottom row slides up
        // the page's panel (the video's title, buttons and Up next). The settings button is told
        // apart by hand: a plain focus search from the seek bar can miss it and find nothing.
        if (isTV && videoShown && !overlayShown && event.keyCode == KeyEvent.KEYCODE_DPAD_DOWN) {
            if (!video.isControllerFullyVisible) {
                if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                    video.showController()
                    video.findViewById<View>(androidx.media3.ui.R.id.exo_progress)?.takeIf { it.isFocusable }?.requestFocus()
                        ?: video.findViewById<View>(androidx.media3.ui.R.id.exo_play_pause)?.requestFocus()
                }
                return true
            }
            val f = currentFocus
            if (style.big) {   // the big controls: rows in order (ControlsStyle)
                val to = style.below(f)
                if (event.action == KeyEvent.ACTION_DOWN && to != null) to.requestFocus()
                else if (event.action == KeyEvent.ACTION_UP && to == null && !holdDown) openOverlay()
                if (event.action == KeyEvent.ACTION_DOWN) holdDown = to != null
                return true
            }
            val bottom = video.findViewById<View>(androidx.media3.ui.R.id.exo_bottom_bar)
            if (inside(f, bottom)) {
                if (event.action == KeyEvent.ACTION_UP) openOverlay()
                return true
            }
            if (event.action == KeyEvent.ACTION_DOWN) {
                val next = f?.focusSearch(View.FOCUS_DOWN)?.takeIf { inside(it, video) && it !== f }
                val gear = video.findViewById<View>(androidx.media3.ui.R.id.exo_settings)?.takeIf { it.isShown }
                when {
                    next != null -> next.requestFocus()
                    gear != null -> gear.requestFocus()
                    else -> openOverlay()
                }
            }
            return true
        }
        if (isTV && videoShown && !overlayShown && style.big && event.keyCode == KeyEvent.KEYCODE_DPAD_UP && video.isControllerFullyVisible) {
            val to = style.above(currentFocus)
            if (to != null) {
                if (event.action == KeyEvent.ACTION_DOWN) to.requestFocus()
                return true
            }
        }
        // OK on the timeline pauses or plays (then Up or Down moves on from there)
        if (ok && isTV && videoShown && !overlayShown && video.isControllerFullyVisible &&
            currentFocus === video.findViewById<View>(androidx.media3.ui.R.id.exo_progress)) {
            if (event.action == KeyEvent.ACTION_UP) player.controller?.let { if (it.playWhenReady) it.pause() else it.play() }
            return true
        }
        // OK held on the page: its video menu. Some WebViews hold back OK's keydown until it's let go,
        // so the page may not see the hold itself; the rest of the press is kept from it (no click).
        if (ok && web != null && currentFocus === web && !(videoShown && fullscreen() && !overlayShown)) {
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) holdSent = false
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount >= 1) {
                if (!holdSent && event.eventTime - event.downTime >= 500) {
                    holdSent = true
                    toPage(JSONObject().put("type", "command").put("name", "hold"))
                }
                if (holdSent) return true
            }
            if (event.action == KeyEvent.ACTION_UP && holdSent) {
                holdSent = false
                return true
            }
        }
        if (ok && offer != null && videoShown && !overlayShown && fullscreen() && !video.isControllerFullyVisible) {
            if (event.action == KeyEvent.ACTION_UP) pressOffer()
            return true
        }
        // OK with the controls hidden (a TV, the video full screen): pause or play at once, like YouTube's app (the onn
        // remote has no play/pause key). The controls come up with it, on play/pause, so OK again plays again
        if (ok && isTV && videoShown && !overlayShown && fullscreen() && !video.isControllerFullyVisible) {
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) player.controller?.let {
                if (it.playWhenReady) it.pause() else it.play()
                video.showController()
                video.findViewById<View>(androidx.media3.ui.R.id.exo_play_pause)?.requestFocus()
            }
            return true
        }
        // remote shortcuts while the video fills the screen and its controls are hidden (SeekExtras)
        if (videoShown && !overlayShown && fullscreen() && !video.isControllerFullyVisible && seek.onKey(event)) return true
        if (event.keyCode == KeyEvent.KEYCODE_SEARCH || event.keyCode == KeyEvent.KEYCODE_VOICE_ASSIST) {
            if (event.action == KeyEvent.ACTION_UP) voiceSearch()
            return true
        }
        return super.dispatchKeyEvent(event)
    }

    // phones: turned sideways = full screen. Tablets (and open foldables) work like a computer: the page stays beside the
    // video either way round, full screen only when asked for (the button), and nothing forces the screen to turn.
    private val tablet get() = !isTV && resources.configuration.smallestScreenWidthDp >= 600
    private var tabletFull = false
    private fun fullscreen() = videoShown && (isTV || inPip() || if (tablet) tabletFull else resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE)

    private fun inPip() = Build.VERSION.SDK_INT >= 26 && isInPictureInPictureMode

    private var overlaySide = false
    /** TV: the page draws a see-through chat over the playing video (a Twitch stream). The remote stays the player's. */
    private var chatOver = false

    fun setChatOver(on: Boolean) {
        if (!isTV || chatOver == (on && videoShown)) return
        chatOver = on && videoShown
        layoutViews()
    }
    private var fromPanel = false   // the controls were just brought back from the page's panel: they open on the buttons, not the bar

    /** The page's panel is on the right (36 % of the width): the video takes the rest, never covered or stretched. */
    fun setOverlaySide(on: Boolean) {
        if (overlaySide == on) return
        overlaySide = on
        if (overlayShown || !on) layoutViews()
    }

    fun openOverlay() {
        if (!isTV || !videoShown || overlayShown || web == null) return
        overlayShown = true
        // at once, not sliding away while the panel comes up (two things moving looked like a glitch)
        video.setControllerAutoShow(false)   // pausing must not bring the controls (and their focus) up over the panel
        video.setControllerAnimationEnabled(false)
        video.hideController()
        video.setControllerAnimationEnabled(!style.big)   // (the big controls never animate)
        layoutViews()
        web?.let { w -> w.post { w.requestFocus() } }   // once it's on screen
        toPage(JSONObject().put("type", "command").put("name", "overlay").put("on", true))
    }

    /** [fromPage]: the page closed it itself (a video picked, Up at the top, the channel opened). */
    fun closeOverlay(fromPage: Boolean) {
        if (!overlayShown) return
        overlayShown = false
        overlaySide = false
        video.setControllerAutoShow(true)
        layoutViews()
        if (videoShown) {
            video.requestFocus()
            if (isTV) {   // Up from the panel: the controls, on the row of buttons under the timeline
                fromPanel = true
                video.showController()
                video.post {
                    val row = if (style.big) style.bottomRow()
                        else video.findViewById<View>(androidx.media3.ui.R.id.exo_settings)?.takeIf { it.isShown && it.isFocusable }
                    (row ?: video.findViewById<View>(androidx.media3.ui.R.id.exo_progress))?.requestFocus()
                    fromPanel = false
                }
            }
        }
        if (!fromPage) toPage(JSONObject().put("type", "command").put("name", "overlay").put("on", false))
    }

    /**
     * Hand the video view to the player again. The picture goes to a surface the player is told
     * about; something else can take it away (an older copy of this screen clearing "its"
     * surface as it closes, after a new one already set its own), and then the video stays black
     * with the sound playing, whatever is played next. Asking again costs nothing.
     */
    fun reattachVideo() {
        val c = player.controller ?: return
        video.player = null
        video.player = c
    }

    fun showVideo(on: Boolean) {
        if (on && !videoShown) video.post { reattachVideo() }
        if (videoShown == on) return
        videoShown = on
        if (!on) tabletFull = false   // (the next video starts beside the page again)
        if (!on) chatOver = false
        video.setControllerAutoShow(on && !overlayShown)   // (not on screen: a pause must not bring its controls up and take the focus)
        if (!on && overlayShown) {
            overlayShown = false
            video.setControllerAutoShow(true)
            toPage(JSONObject().put("type", "command").put("name", "overlay").put("on", false))
        }
        layoutViews()
        if (on && isTV) {
            video.requestFocus()
            video.showController()
        }
    }

    /** Video above the page (16:9), or filling the screen, or not there at all. */
    /** The full-screen button (phones): turn the picture to the other way. With auto-rotate on, it's
     *  held there until the phone is really turned that way; then turning the phone works as usual
     *  again. With auto-rotate off it stays held (letting go would mean "upright", the phone's
     *  setting): the button, or Back, is then the way in and out. */
    private var turning: android.view.OrientationEventListener? = null
    private var settingFullButton = false

    /** The phone's own Auto-rotate setting (quick settings). */
    private fun autoRotate() = runCatching {
        android.provider.Settings.System.getInt(contentResolver, android.provider.Settings.System.ACCELEROMETER_ROTATION) == 1
    }.getOrDefault(true)

    private fun toggleFullscreen() {
        if (isTV) return
        setFullscreen(!fullscreen())
    }

    private fun setFullscreen(goFull: Boolean) {
        if (tablet) {
            tabletFull = goFull
            if (requestedOrientation != ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED) requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
            layoutViews()
            root.requestApplyInsets()
            return
        }
        requestedOrientation = if (goFull) ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        turning?.disable()
        turning = null
        if (!autoRotate()) return   // held until the button (or Back) says otherwise
        turning = object : android.view.OrientationEventListener(this) {
            override fun onOrientationChanged(deg: Int) {
                if (deg == ORIENTATION_UNKNOWN || !autoRotate()) return
                val upright = deg < 25 || deg > 335
                val sideways = deg in 65..115 || deg in 245..295
                if ((goFull && sideways) || (!goFull && upright)) {
                    requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                    disable()
                    turning = null
                }
            }
        }.also { if (it.canDetectOrientation()) it.enable() else { turning = null } }
    }

    private fun layoutViews() {
        refreshBack()   // (the video, the panel or full screen changed)
        val full = fullscreen()
        if (!isTV) {   // (its icon: enter or leave full screen)
            settingFullButton = true
            try { video.setFullscreenButtonState(full) } finally { settingFullButton = false }
        }
        val inCorner = cornerWanted()
        placeVideo(inCorner)
        if (inCorner) {
            cornerLayout()
        } else if (!videoShown) {
            video.visibility = View.GONE
        } else {
            val lp = video.layoutParams as LinearLayout.LayoutParams
            video.visibility = View.VISIBLE
            if (full) {
                lp.height = 0
                lp.weight = 1f
            } else {
                lp.weight = 0f
                lp.height = resources.displayMetrics.widthPixels * 9 / 16
                // (a tablet held sideways: the page keeps room below the video)
                if (tablet) lp.height = minOf(lp.height, resources.displayMetrics.heightPixels * 58 / 100)
            }
            video.layoutParams = lp
        }
        column.setPadding(0, 0, if (isTV && overlayShown && overlaySide) resources.displayMetrics.widthPixels * 36 / 100 else 0, 0)
        video.useController = !inPip() && !inCorner
        applyControlsStyle()
        if (!full) gestures.resetBrightness()
        hdrBrightness()
        val over = isTV && chatOver && full && !overlayShown && !inPip()
        web?.isFocusable = !over
        web?.isFocusableInTouchMode = !over
        web?.visibility = if (full && !overlayShown && !over) View.GONE else View.VISIBLE
        if (over && web?.hasFocus() == true) video.requestFocus()
        if ((web?.visibility != View.GONE && !over) || inPip()) note?.clear()   // (the page's own note shows with it)
        // over the video, the page is see-through: only its panel shows
        web?.setBackgroundColor(if (overlayShown || over) Color.TRANSPARENT else Color.parseColor("#0F0F10"))
        val bars = WindowInsetsControllerCompat(window, root)
        if (full) {
            bars.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            bars.hide(WindowInsetsCompat.Type.systemBars())
        } else {
            bars.show(WindowInsetsCompat.Type.systemBars())
        }
        root.requestApplyInsets()
        keepAwake()
    }

    /** Phones: an HDR video full screen gets full brightness (VideoGestures). */
    private fun hdrBrightness() {
        if (!::gestures.isInitialized || !::player.isInitialized) return
        gestures.hdrBrightness(!isTV && fullscreen() && !inPip() && Decoders.playingHdr(player.controller))
    }

    /** The page's text box (now writable, and focused): the keyboard. */
    fun showKeyboard() {
        val w = web ?: return
        if (!w.hasFocus()) w.requestFocus()   // (already focused: asking again can move the page's focus elsewhere)
        getSystemService(InputMethodManager::class.java)?.showSoftInput(w, InputMethodManager.SHOW_IMPLICIT)
    }

    // ---- the corner player (browsing with a video playing): the page says where its corner picture is
    // (videoCorner), and the video is drawn there, live, over the page; not focusable (the remote stays on the page)
    private var corner: JSONObject? = null

    fun setCorner(o: JSONObject?) {
        corner = o
        layoutViews()
    }

    private fun cornerWanted() = !videoShown && corner != null && !inPip() && web != null &&
        ::player.isInitialized && player.controller?.currentMediaItem != null

    /** The video into the corner (over the page: the root's last view) or back above the page (the column). */
    private fun placeVideo(inCorner: Boolean) {
        if (inCorner && video.parent !== root) {
            (video.parent as? ViewGroup)?.removeView(video)
            root.addView(video, FrameLayout.LayoutParams(1, 1))
            video.isFocusable = false
            video.descendantFocusability = ViewGroup.FOCUS_BLOCK_DESCENDANTS   // (nothing in it either: the QA report's m12, an unlabelled stop)
            video.setControllerAutoShow(false)
            video.hideController()
            video.setOnTouchListener { _, e ->   // (a tap on it: back to the video, as on the page's corner player)
                if (e.action == MotionEvent.ACTION_UP) toPage(JSONObject().put("type", "command").put("name", "dockOpen"))
                true
            }
            appLock.restack()
            video.post { reattachVideo() }
        } else if (!inCorner && video.parent !== column) {
            (video.parent as? ViewGroup)?.removeView(video)
            column.addView(video, 0, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0))
            video.isFocusable = true
            video.descendantFocusability = ViewGroup.FOCUS_BEFORE_DESCENDANTS
            video.setOnTouchListener(gestures)
            video.setControllerAutoShow(videoShown && !overlayShown)
            video.post { reattachVideo() }
        }
    }

    /** Where the page's corner picture is, in this screen's pixels: the page's own pixels times its width here. */
    private fun cornerLayout() {
        val o = corner ?: return
        val w = web ?: return
        val vw = o.optDouble("vw", 0.0)
        if (vw <= 0 || w.width <= 0) { w.post { if (corner === o) layoutViews() }; return }
        val s = w.width / vw
        val lp = FrameLayout.LayoutParams((o.optDouble("w") * s).toInt().coerceAtLeast(1), (o.optDouble("h") * s).toInt().coerceAtLeast(1))
        lp.gravity = android.view.Gravity.TOP or android.view.Gravity.START
        lp.leftMargin = w.left + (o.optDouble("x") * s).toInt()
        lp.topMargin = w.top + (o.optDouble("y") * s).toInt()
        video.layoutParams = lp
        video.visibility = View.VISIBLE
    }

    private fun keepAwake() {
        val on = (videoShown || cornerWanted()) && player.controller?.isPlaying == true
        if (on) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        layoutViews()
    }

    /** Leaving the app (home button) while a video plays on a phone: keep it in a small window. */
    override fun onUserLeaveHint() {
        super.onUserLeaveHint()
        if (Build.VERSION.SDK_INT >= 26 && !isTV && videoShown && player.controller?.isPlaying == true &&
            packageManager.hasSystemFeature(PackageManager.FEATURE_PICTURE_IN_PICTURE)
        ) {
            runCatching { enterPictureInPictureMode(PictureInPictureParams.Builder().setAspectRatio(Rational(16, 9)).build()) }
        }
    }

    override fun onPictureInPictureModeChanged(isInPictureInPictureMode: Boolean, newConfig: Configuration) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig)
        // the little window was closed (its X, or swiped away): Android stopped this screen while it was in the
        // window, so onStop kept the video going; closing it means stop, not "carry on as sound"
        if (!isInPictureInPictureMode && !started && !chatPip) {   // (the chat's window plays nothing here)
            player.pause()
            player.hidden = true
            video.player = null
        }
        if (!isInPictureInPictureMode) chatPip = false
        layoutViews()
    }

    // Back (SDK 36, predictive back): Android 13 and up sends it to backCallback, registered only while Back has
    // somewhere to go in the app (refreshBack); otherwise, on a phone at Home with nothing open, the system takes it
    // and the app goes to the background with Android's own animation (as moveTaskToBack did). A TV always takes it:
    // "Press Back again to leave". Older Androids still call onBackPressed. Back no longer reaches the views' own keys
    // on 13 and up, so the caption mover and Up next's card are asked here first.
    private val backCallback by lazy {
        if (Build.VERSION.SDK_INT >= 33) android.window.OnBackInvokedCallback { handleBack() } else null
    }
    private var backRegistered = false

    /** Back's state changed (any thread): register or unregister the callback to match. */
    fun refreshBack() {
        if (Build.VERSION.SDK_INT < 33) return
        if (android.os.Looper.myLooper() != android.os.Looper.getMainLooper()) { runOnUiThread { refreshBack() }; return }
        val cb = backCallback ?: return
        val w = web
        val want = isTV || blackout != null || pageWantsBack || overlayShown || (videoShown && fullscreen()) || backKind == "tab"
            || (::captions.isInitialized && captions.moving) || (::upNext.isInitialized && upNext.shown)
            || (backKind != "home" && w != null && w.canGoBack())
        if (want == backRegistered) return
        if (want) onBackInvokedDispatcher.registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, cb)
        else onBackInvokedDispatcher.unregisterOnBackInvokedCallback(cb)
        backRegistered = want
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = handleBack()

    /** Back, from the system (onBackPressed, or backCallback on Android 13 and up) or the phone remote (Bridge.remoteKey). */
    fun handleBack() {
        val w = web
        when {
            // the screen turned off for listening: any key but the volume turns it back on (dispatchKeyEvent), Back too
            blackout != null -> screenOff(false)
            ::captions.isInitialized && captions.moving -> captions.cancelMove()
            ::upNext.isInitialized && upNext.shown -> upNext.cancel()
            pageWantsBack -> toPage(JSONObject().put("type", "command").put("name", "back"))
            // the page closes its own menu first, then the panel (it calls closeOverlay)
            overlayShown -> toPage(JSONObject().put("type", "command").put("name", "back"))
            // TV, the player's controls up: Back hides them first, and again leaves the video, as most TV apps do (the
            // owner's pick on the UI audit, 2026-11-06)
            videoShown && isTV && video.isControllerFullyVisible -> video.hideController()
            // TV: the video fills the screen, so Back first leaves it (the page goes back too)
            videoShown && isTV -> toPage(JSONObject().put("type", "command").put("name", "back"))
            videoShown && fullscreen() -> setFullscreen(false)
            // one of the page's tabs (For you, Search, Library…): Back goes Home, not through every tab you opened
            backKind == "tab" -> web?.evaluateJavascript("location.hash = '#/'", null)
            backKind == "home" || w == null || !w.canGoBack() -> leave()
            else -> w.goBack()
        }
    }

    /** The page's kind (Bridge.setBack): "home" (Back asks, then leaves), "tab" (Back goes Home), "" (its own history). */
    @Volatile
    var backKind = ""
        set(v) { field = v; refreshBack() }
    private var leaveAskedAt = 0L

    /** Back on Home: on a TV, "Press Back again to leave" first. Leaving, the page stops a video (music and Sound only go on). */
    private fun leave() {
        val now = android.os.SystemClock.elapsedRealtime()
        if (isTV && now - leaveAskedAt > 2500) {
            leaveAskedAt = now
            Toast.makeText(this, "Press Back again to leave Encore TV", Toast.LENGTH_SHORT).show()
            return
        }
        leaveAskedAt = 0
        if (isTV) toPage(JSONObject().put("type", "command").put("name", "leave").put("soundOnly", player.audioOnlyChosen))
        moveTaskToBack(true)
    }

    /** A message for the web page (see window.__encoreTVNative in web-tv/app.js). */
    /** The passkey sheet's answer, back to the page (passkey.js). */
    fun passkeyDone(id: String, result: JSONObject) {
        web?.evaluateJavascript("window.__passkeyDone&&window.__passkeyDone(${JSONObject.quote(id)},${JSONObject.quote(result.toString())})", null)
    }

    private fun tellTracks(c: Player) {
        val id = c.currentMediaItem?.mediaId ?: return
        runCatching { toPage(quality.tracks.listJson().put("type", "tracklist").put("id", id)) }
    }

    fun toPage(msg: JSONObject) {
        if (msg.optString("type") == "state") {
            lastSnapshot = JSONObject().put("id", msg.optString("id")).put("pos", msg.optDouble("pos"))
                .put("dur", msg.optDouble("dur")).put("playing", msg.optBoolean("playing")).toString()
        }
        web?.evaluateJavascript("window.__encoreTVNative&&window.__encoreTVNative(${JSONObject.quote(msg.toString())})", null)
    }

    // ---------------------------------------------------------------- voice search
    /** The remote's search/mic button, or the page's mic button: Android's speech prompt (the app needs
     *  no microphone permission; the mic is on only while the prompt shows), then search for the words. */
    fun voiceSearch() {
        val i = android.content.Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL, android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(android.speech.RecognizerIntent.EXTRA_PROMPT, "Search YouTube")
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(i, VOICE)
        } catch (e: android.content.ActivityNotFoundException) {
            Toast.makeText(this, "Voice search isn't available on this device", Toast.LENGTH_LONG).show()
        }
    }

    /** The phone remote's mic in its Type box (the owner's n1, 2026-12-18): Android's speech prompt, as voiceSearch,
     *  and the words go back to the page ({type: "heard", text}) to type on the TV; nothing when it's cancelled. */
    fun listen(prompt: String) {
        val i = android.content.Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL, android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(android.speech.RecognizerIntent.EXTRA_PROMPT, prompt.take(80).ifBlank { "Say what to type" })
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(i, LISTEN)
        } catch (e: android.content.ActivityNotFoundException) {
            Toast.makeText(this, "Speech isn't available on this device", Toast.LENGTH_LONG).show()
        }
    }

    override fun onSearchRequested(): Boolean {
        voiceSearch()
        return true
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: android.content.Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (appLock.onResult(requestCode, resultCode)) return
        if (requestCode == LISTEN) {
            val heard = if (resultCode == RESULT_OK) data?.getStringArrayListExtra(android.speech.RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.trim() else null
            if (!heard.isNullOrEmpty()) toPage(JSONObject().put("type", "heard").put("text", heard.take(300)))
            return
        }
        if (requestCode != VOICE || resultCode != RESULT_OK) return
        val text = data?.getStringArrayListExtra(android.speech.RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.trim()
        if (!text.isNullOrEmpty()) searchFor(text)
    }

    /** Search the page for the words, once it's ready to take them: the mic key can open the app from elsewhere on the
     *  box, and the words may come back before the page has loaded (asked every half second, up to 20 s). */
    private fun searchFor(text: String) {
        val msg = JSONObject().put("type", "command").put("name", "search").put("text", text.take(200))
        var tries = 0
        fun send() {
            val w = web
            if (w == null) { if (++tries < 40) window.decorView.postDelayed({ send() }, 500); return }
            w.evaluateJavascript("typeof window.__encoreTVNative === 'function' && document.readyState === 'complete'") { ready ->
                when {
                    ready == "true" && tries == 0 -> toPage(msg)
                    ready == "true" -> w.postDelayed({ toPage(msg) }, 800)   // (just loaded: the page's own start first)
                    ++tries < 40 -> w.postDelayed({ send() }, 500)
                }
            }
        }
        send()
    }

    private companion object {
        const val VOICE = 7
        const val LISTEN = 8
        const val NOTIFY_PERMISSION = 1
        const val STORAGE_PERMISSION = 3
    }

    // ---------------------------------------------------------------- server address (from the music app)
    fun showSetup(error: String?) {
        web?.let { (it.parent as? ViewGroup)?.removeView(it); it.destroy() }
        overlayShown = false
        video.setControllerAutoShow(true)
        web = null
        pageTrusted = false
        showVideo(false)
        root.removeAllViews()
        val dp = { n: Int -> TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), resources.displayMetrics).toInt() }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            if (isTV) setPadding(dp(48), dp(16), dp(48), dp(16)) else setPadding(dp(28), dp(28), dp(28), dp(28))
        }
        fun text(s: String, size: Float, color: String) = TextView(this).apply {
            text = s
            textSize = size
            setTextColor(Color.parseColor(color))
            setPadding(0, 0, 0, dp(12))
        }
        box.addView(text("Encore TV", if (isTV) 24f else 32f, "#F1F1F3"))
        // found on the home network: one button each (a TV box has no keyboard to type with)
        val lanNote = text("Looking for Encore TV on your home network…", 15f, "#A8A8B0")
        box.addView(lanNote)
        val lanList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        box.addView(lanList, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        box.addView(text(if (isTV) "Or type Encore TV's address with the keys below (the one you open in Chrome), then Connect." else "Or enter Encore TV's address, the one you open in Chrome (for example https://encore-tv.your-tailnet.ts.net, or http://192.168.1.10:8082 at home).", 15f, "#A8A8B0"))
        val field = EditText(this).apply {
            setText(Prefs.server(this@MainActivity) ?: "https://")
            setTextColor(Color.parseColor("#F1F1F3"))
            setHintTextColor(Color.parseColor("#6B6B73"))
            hint = "https://encore-tv.your-tailnet.ts.net"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
            isSingleLine = true
        }
        // phones: the system keyboard. TV boxes: many don't bring one up here, so the screen has its
        // own, driven with the remote (keys below), and the system one stays out of the way.
        if (isTV) {
            field.showSoftInputOnFocus = false
            field.isFocusable = false
        } else {
            field.setOnClickListener {
                field.post { getSystemService(InputMethodManager::class.java)?.showSoftInput(field, InputMethodManager.SHOW_IMPLICIT) }
            }
        }
        field.setSelection(field.text.length)
        box.addView(field, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        var firstKey: View? = null
        if (isTV) {
            fun type(t: String) {
                val e = field.text
                val at = field.selectionStart.coerceIn(0, e.length)
                e.insert(at, t)
                field.setSelection((at + t.length).coerceAtMost(e.length))
            }
            fun back() {
                val at = field.selectionStart.coerceIn(0, field.text.length)
                if (at > 0) field.text.delete(at - 1, at)
            }
            val rows = listOf("1234567890", "qwertyuiop", "asdfghjkl-", "zxcvbnm.:/")
            val keys = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(0, dp(8), 0, 0) }
            fun key(row: LinearLayout, label: String, weight: Float, run: () -> Unit): Button {
                val b = Button(this).apply {
                    text = label
                    isAllCaps = false
                    textSize = 16f
                    minHeight = 0
                    minimumHeight = 0
                    setPadding(0, dp(6), 0, dp(6))
                    setOnClickListener { run() }
                }
                row.addView(b, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, weight))
                return b
            }
            for (r in rows) {
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                for (c in r) {
                    val b = key(row, c.toString(), 1f) { type(c.toString()) }
                    if (firstKey == null) firstKey = b
                }
                keys.addView(row)
            }
            val extra = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            key(extra, "https://", 2f) { type("https://") }
            key(extra, "encore-tv.", 2f) { type("encore-tv.") }
            key(extra, ".ts.net", 2f) { type(".ts.net") }
            key(extra, ".com", 1.5f) { type(".com") }
            key(extra, "⌫", 1.2f) { back() }
            key(extra, "Clear", 1.3f) { field.setText(""); }
            keys.addView(extra)
            box.addView(keys, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        val status = text(error ?: "", 14f, "#FF6B76")
        val go = Button(this).apply { text = "Connect" }
        box.addView(go, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(12) })
        box.addView(status)
        val connect = { typed: String ->
            var url = typed.trim().trimEnd('/')
            if (!url.startsWith("http://") && !url.startsWith("https://")) url = "https://$url"
            go.isEnabled = false
            status.setTextColor(Color.parseColor("#A8A8B0"))
            status.text = "Checking…"
            thread {
                val site = Http.site(url)
                runOnUiThread {
                    go.isEnabled = true
                    if (site == "tv") {
                        Prefs.setServer(this, url)
                        showWeb(url)
                    } else {
                        status.setTextColor(Color.parseColor("#FF6B76"))
                        status.text = if (site == "music") {
                            "That's Encore's music address. Encore TV has its own: usually the same with encore-tv instead of encore (or port 8082 at home)."
                        } else {
                            "Couldn't find Encore TV at $url. Check the address, and that this device can reach it (Tailscale on, or the same Wi-Fi)."
                        }
                    }
                }
            }
        }
        go.setOnClickListener { connect(field.text.toString()) }
        field.setOnEditorActionListener { _, _, _ -> connect(field.text.toString()); true }
        // in a scroll view: on a small screen, moving down to Connect scrolls it into view
        val scroll = ScrollView(this).apply { isFillViewport = true; addView(box) }
        root.addView(scroll, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        appLock.restack()
        (firstKey ?: field).requestFocus()
        thread {
            val found = Lan.scan(this)
            runOnUiThread {
                if (field.parent == null || !box.isAttachedToWindow) return@runOnUiThread
                lanNote.text = if (found.isEmpty()) "" else "Found on your home network — choose it:"
                lanNote.visibility = if (found.isEmpty()) View.GONE else View.VISIBLE
                found.forEachIndexed { i, url ->
                    val b = Button(this).apply {
                        text = url.removePrefix("http://")
                        textSize = 18f
                        setOnClickListener { connect(url) }
                    }
                    lanList.addView(b, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(8) })
                    if (i == 0 && field.text.toString().trim().let { it.isEmpty() || it == "https://" }) b.requestFocus()
                }
            }
        }
    }

    // ---------------------------------------------------------------- the app itself
    @SuppressLint("SetJavaScriptEnabled")
    private fun showWeb(server: String) {
        root.removeAllViews()
        (column.parent as? ViewGroup)?.removeView(column)
        val origin = Uri.parse(server)
        CookieManager.getInstance().setAcceptCookie(true)
        val w = WebView(this)
        w.setBackgroundColor(Color.parseColor("#0F0F10"))
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            userAgentString = "$userAgentString EncoreTVAndroid/${BuildConfig.VERSION_NAME}"
            // (0.2.301) On a TV a page's viewport tag counts, as in a browser: the new look lays a TV out 1280 wide
            // (lib/tv.ts) and fits it to the screen; without this the web view kept the box's own width (960 on most)
            // and the new look lost its menu. Today's page asks for the device's width, so it's the same as before.
            if (isTV) {
                useWideViewPort = true
                loadWithOverviewMode = true
            }
        }
        w.addJavascriptInterface(Bridge(this), "EncoreTVAndroid")
        w.webChromeClient = WebChromeClient()
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val u = request.url
                if (u.scheme == origin.scheme && u.authority == origin.authority) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, u)) }   // other sites open in the browser
                return true
            }

            override fun doUpdateVisitedHistory(view: WebView, url: String?, isReload: Boolean) {
                val u = Uri.parse(url ?: "")
                pageTrusted = u.scheme == origin.scheme && u.authority == origin.authority
                refreshBack()   // (somewhere to go back to now, or not)
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                pageWantsBack = false
                setChatOver(false)   // (a new page draws no chat yet)
                remoteVolume = false   // (a page that had a remote open is gone: the volume keys are the phone's again)
                val u = Uri.parse(url ?: "")
                pageTrusted = u.scheme == origin.scheme && u.authority == origin.authority
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame && view.copyBackForwardList().size <= 1) {
                    showSetup("Couldn't open $server (${error.description}). Is the server running and reachable from here?")
                }
            }

            // the page's renderer crashed or was ended for memory: unhandled, Android ends the whole app
            // (and what's playing with it). Throw the dead page away and open it again.
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                (view.parent as? ViewGroup)?.removeView(view)
                view.destroy()
                if (view === web) { web = null; pageTrusted = false; showWeb(server) }
                return true
            }
        }
        // "Save the file to this device": a video downloaded to the server, into Downloads (from the music app)
        w.setDownloadListener { url, ua, disposition, mime, _ ->
            // Android 8 and 9 need the storage permission to save into Downloads (asked once, then the save goes ahead)
            if (Build.VERSION.SDK_INT <= 28 && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
                pendingDownload = { saveDownload(url, ua, disposition, mime) }
                requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), STORAGE_PERMISSION)
            } else saveDownload(url, ua, disposition, mime)
        }
        root.addView(column, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        // TV: the page lies over the video (the video fills the screen there anyway), so its panel can
        // show over a playing video; phones: the page sits below the video
        if (isTV) root.addView(w, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        else column.addView(w, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        web = w
        w.loadUrl(startUrl(server))
        if (isTV) w.requestFocus()
        Updater.maybeCheck(this)
        Alerts.schedule(this)   // (phones: new episodes and videos, about hourly)
        KidAsks.schedule(this)   // (phones of profiles with kids profiles: their asks, every 15 minutes or so)
        PushNudges.start(this)   // (phones: Get it ready as it happens, through the ntfy app)
        appLock.restack()
        root.requestApplyInsets()
    }

    /** A file the page downloads (Save to this device), into Downloads. */
    private fun saveDownload(url: String, ua: String, disposition: String?, mime: String?) {
        try {
            val name = URLUtil.guessFileName(url, disposition, mime)
            val req = DownloadManager.Request(Uri.parse(url))
                .addRequestHeader("User-Agent", ua)
                .setMimeType(mime)
                .setTitle(name)
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "Encore TV/$name")
            Http.cookie(url)?.let { req.addRequestHeader("Cookie", it) }
            (getSystemService(DOWNLOAD_SERVICE) as DownloadManager).enqueue(req)
            Toast.makeText(this, "Downloading $name to Downloads/Encore TV", Toast.LENGTH_SHORT).show()
        } catch (e: Exception) {
            Toast.makeText(this, "Couldn't download: ${e.message}", Toast.LENGTH_LONG).show()
        }
    }

    private var pendingDownload: (() -> Unit)? = null

    private fun storageAnswer(grantResults: IntArray) {
        val go = pendingDownload; pendingDownload = null
        if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) go?.invoke()
        else Toast.makeText(this, "Saving files needs the storage permission on this version of Android", Toast.LENGTH_LONG).show()
    }

    /** The notification's controls need a permission on Android 13+: asked once, the first time something plays here
     *  (not when the app opens), never on a TV, and never again after an answer. */
    fun askNotificationsOnce() {
        if (Build.VERSION.SDK_INT < 33 || isTV || Prefs.askedNotifications(this)) return
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) return
        Prefs.setAskedNotifications(this)
        requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), NOTIFY_PERMISSION)
    }

    /** Alerts switched on in Account: they need the notification permission, so it's asked for (again) if missing; once
     *  Android stops asking, its settings page for this app opens instead. */
    fun askNotificationsAgain() {
        if (isTV) return
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            Prefs.setAskedNotifications(this)
            if (shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS) || !Prefs.askedAlerts(this)) {
                Prefs.setAskedAlerts(this)
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), NOTIFY_PERMISSION)
                return
            }
        }
        if (!androidx.core.app.NotificationManagerCompat.from(this).areNotificationsEnabled()) {
            runCatching { startActivity(Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, packageName)) }
        }
    }
}

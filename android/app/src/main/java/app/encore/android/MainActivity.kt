package app.encore.android

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.DownloadManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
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
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.media3.common.util.UnstableApi
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Encore's screens are the same as on the web (the server's own pages, in a WebView);
 * the music plays in PlaybackService.
 */
@UnstableApi
class MainActivity : Activity() {
    companion object {
        private const val VIZ_PERMISSION = 2
        private const val NOTIFY_PERMISSION = 1
        private const val STORAGE_PERMISSION = 3

        // battery-saving messages: once each per app session, so flipping views stays quiet
        private var toldVizOn = false
        private var toldVizOff = false
    }

    lateinit var player: PlayerLink

    /** The page's origin is the Encore server's (set on the UI thread, read by Bridge on WebView threads). */
    @Volatile
    var pageTrusted = false
    private lateinit var root: FrameLayout
    private var web: WebView? = null

    /** A TV box (Android TV / Google TV): remote control, no touch. */
    val isTV by lazy { (getSystemService(UI_MODE_SERVICE) as android.app.UiModeManager).currentModeType == android.content.res.Configuration.UI_MODE_TYPE_TELEVISION }

    /** The fingerprint / face / screen-lock cover (Account → App lock). */
    lateinit var appLock: AppLock

    /** Casting to a Chromecast (the page's Cast button). */
    val chromecast by lazy { Chromecast(this) { web?.evaluateJavascript(it, null) } }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#0F0F10")) }
        setContentView(root)
        appLock = AppLock(this, root, !isTV) { web?.evaluateJavascript(it, null) }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime() or WindowInsetsCompat.Type.displayCutout())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        player = PlayerLink(this) { toPage(it) }
        player.connect()
        NativeEvents.listener = { toPage(it) }
        val server = Prefs.server(this)
        if (server == null) showSetup(null) else showWeb(server)
    }

    override fun onStart() {
        super.onStart()
        player.visible = true
        appLock.onStart()
    }

    override fun onStop() {
        player.visible = false
        appLock.onStop()
        super.onStop()
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: android.content.Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        appLock.onResult(requestCode, resultCode)
    }

    override fun onPause() {
        super.onPause()
        CookieManager.getInstance().flush()
        VizTap.stop()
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

    private fun startUrl(server: String): String {
        val link = linkIn(intent) ?: return server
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
        val link = linkIn(intent) ?: return
        val server = Prefs.server(this)
        if (server != null && ownSite(link, server)) { web?.loadUrl(link); return }
        web?.evaluateJavascript("location.hash = '#/open?u=' + encodeURIComponent(" + JSONObject.quote(link) + ")", null)
    }

    override fun onResume() {
        refreshBack()
        super.onResume()
        if (vizWanted) setVisualizer(true)
        if (web != null) Updater.maybeCheck(this)
    }

    // ---------------------------------------------------------------- visualizer
    private var vizWanted = false

    fun setVisualizer(on: Boolean) {
        vizWanted = on
        if (!on) {
            if (VizTap.stop() && !toldVizOff) {
                toldVizOff = true
                Toast.makeText(this, "Battery saving back on", Toast.LENGTH_SHORT).show()
            }
            return
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), VIZ_PERMISSION)
            return
        }
        val ok = VizTap.start { msg -> runOnUiThread { toPage(msg) } }
        if (ok && VizTap.leftLowPower && !toldVizOn) {
            toldVizOn = true
            Toast.makeText(
                this,
                "Visualizer on: battery saving is paused while it shows (it needs to hear the music). It comes back when you leave it.",
                Toast.LENGTH_LONG,
            ).show()
        }
        toPage(JSONObject().put("type", "vizstate").put("on", ok))
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == STORAGE_PERMISSION) { storageAnswer(grantResults); return }
        if (requestCode != VIZ_PERMISSION) return
        if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) setVisualizer(vizWanted)
        else {
            vizWanted = false
            toPage(JSONObject().put("type", "vizstate").put("on", false).put("denied", true))
        }
    }

    override fun onDestroy() {
        if (NativeEvents.listener != null) NativeEvents.listener = null
        player.release()
        web?.destroy()
        super.onDestroy()
    }

    // Back (SDK 36, predictive back): Android 13 and up sends it to backCallback while the page has a page to go back
    // to (refreshBack); otherwise the system takes it and the app goes to the background with Android's own animation
    // (as moveTaskToBack did). Older Androids still call onBackPressed.
    private val backCallback by lazy {
        if (Build.VERSION.SDK_INT >= 33) android.window.OnBackInvokedCallback { web?.goBack(); refreshBack() } else null
    }
    private var backRegistered = false

    private fun refreshBack() {
        if (Build.VERSION.SDK_INT < 33) return
        val cb = backCallback ?: return
        val want = web?.canGoBack() == true
        if (want == backRegistered) return
        if (want) onBackInvokedDispatcher.registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, cb)
        else onBackInvokedDispatcher.unregisterOnBackInvokedCallback(cb)
        backRegistered = want
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val w = web
        if (w != null && w.canGoBack()) w.goBack() else moveTaskToBack(true)
    }

    /** The passkey sheet's answer, back to the page (passkey.js). */
    fun passkeyDone(id: String, result: JSONObject) {
        web?.evaluateJavascript("window.__passkeyDone&&window.__passkeyDone(${JSONObject.quote(id)},${JSONObject.quote(result.toString())})", null)
    }

    /** A message for the web page (see window.__encoreNative in app.js). */
    /** OK on a text box (TV boxes): the page made it writable and focused; bring up the keyboard for it. */
    fun showKeyboard() {
        val w = web ?: return
        if (!w.hasFocus()) w.requestFocus()   // (already focused: asking again can move the page's focus elsewhere)
        getSystemService(InputMethodManager::class.java)?.showSoftInput(w, InputMethodManager.SHOW_IMPLICIT)
    }

    fun toPage(msg: JSONObject) {
        web?.evaluateJavascript("window.__encoreNative&&window.__encoreNative(${JSONObject.quote(msg.toString())})", null)
    }

    // ---------------------------------------------------------------- server address
    fun showSetup(error: String?) {
        web?.let { root.removeView(it); it.destroy() }
        web = null
        pageTrusted = false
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
        box.addView(text("Encore", if (isTV) 24f else 32f, "#F1F1F3"))
        // a TV box: the servers found on the home network are buttons (no keyboard to type with)
        val lanNote = text("Looking for Encore on your home network…", 15f, "#A8A8B0")
        val lanList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        if (isTV) {
            box.addView(lanNote)
            box.addView(lanList, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        }
        box.addView(text(if (isTV) "Or type your Encore server's address with the keys below (the one you open in Chrome), then Connect."
            else "Enter your Encore server's address, the one you open in Chrome (for example https://encore.your-tailnet.ts.net).", 15f, "#A8A8B0"))
        val field = EditText(this).apply {
            setText(Prefs.server(this@MainActivity) ?: "https://")
            setTextColor(Color.parseColor("#F1F1F3"))
            setHintTextColor(Color.parseColor("#6B6B73"))
            hint = "https://encore.your-tailnet.ts.net"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
            isSingleLine = true
        }
        // phones: the system keyboard. TV boxes: many don't bring one up here, so the screen has its
        // own, driven with the remote (keys below), and the system one stays out of the way.
        if (isTV) {
            field.showSoftInputOnFocus = false
            field.isFocusable = false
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
            key(extra, "encore.", 2f) { type("encore.") }
            key(extra, ".ts.net", 2f) { type(".ts.net") }
            key(extra, ".com", 1.5f) { type(".com") }
            key(extra, "⌫", 1.2f) { back() }
            key(extra, "Clear", 1.3f) { field.setText("") }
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
                val ok = Http.isEncore(url)
                runOnUiThread {
                    go.isEnabled = true
                    if (ok) {
                        Prefs.setServer(this, url)
                        showWeb(url)
                    } else {
                        status.setTextColor(Color.parseColor("#FF6B76"))
                        status.text = "Couldn't find Encore at $url. Check the address, and that this ${if (isTV) "device" else "phone"} can reach it (Tailscale on, or the same Wi-Fi)."
                    }
                }
            }
        }
        go.setOnClickListener { connect(field.text.toString()) }
        field.setOnEditorActionListener { _, _, _ -> connect(field.text.toString()); true }
        // in a scroll view: on a small screen, moving down to Connect scrolls it into view
        val scroll = android.widget.ScrollView(this).apply { isFillViewport = true; addView(box) }
        root.addView(scroll, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        appLock.restack()
        if (isTV) (firstKey ?: field).requestFocus()
        if (isTV) thread {
            val found = Lan.scan(this)
            runOnUiThread {
                if (box.parent == null || !box.isAttachedToWindow) return@runOnUiThread
                lanNote.text = if (found.isEmpty()) "" else "Found on your home network, choose it:"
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
        val origin = Uri.parse(server)
        CookieManager.getInstance().setAcceptCookie(true)
        val w = WebView(this)
        w.setBackgroundColor(Color.parseColor("#0F0F10"))
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            @Suppress("DEPRECATION")
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            userAgentString = "$userAgentString EncoreAndroid/${BuildConfig.VERSION_NAME}"
        }
        // keep the page responsive with the screen off, so the queue keeps moving
        w.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false)
        w.addJavascriptInterface(Bridge(this), "EncoreAndroid")
        w.webChromeClient = WebChromeClient()
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val u = request.url
                if (u.scheme == origin.scheme && u.authority == origin.authority) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, u)) }   // other sites open in the browser
                return true
            }

            override fun doUpdateVisitedHistory(view: WebView, url: String?, isReload: Boolean) {
                refreshBack()   // (a page to go back to now, or not)
                val u = Uri.parse(url ?: "")
                pageTrusted = u.scheme == origin.scheme && u.authority == origin.authority
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                val u = Uri.parse(url ?: "")
                pageTrusted = u.scheme == origin.scheme && u.authority == origin.authority
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame && view.copyBackForwardList().size <= 1) {
                    showSetup("Couldn't open $server (${error.description}). Is the server running and reachable from this ${if (isTV) "device" else "phone"}?")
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
        w.setDownloadListener { url, ua, disposition, mime, _ ->
            // Android 8 and 9 need the storage permission to save into Downloads (asked once, then the save goes ahead)
            if (Build.VERSION.SDK_INT <= 28 && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
                pendingDownload = { saveDownload(url, ua, disposition, mime) }
                requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), STORAGE_PERMISSION)
            } else saveDownload(url, ua, disposition, mime)
        }
        root.addView(w, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        web = w
        if (isTV) w.requestFocus()   // (the remote's arrows go to the page)
        w.loadUrl(startUrl(server))
        Updater.maybeCheck(this)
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
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "Encore/$name")
            Http.cookie(url)?.let { req.addRequestHeader("Cookie", it) }
            (getSystemService(DOWNLOAD_SERVICE) as DownloadManager).enqueue(req)
            Toast.makeText(this, "Downloading $name to Downloads/Encore", Toast.LENGTH_SHORT).show()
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
}

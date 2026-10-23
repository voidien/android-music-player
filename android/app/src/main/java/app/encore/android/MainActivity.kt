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
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.webkit.CookieManager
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

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#0F0F10")) }
        setContentView(root)
        appLock = AppLock(this, root, !isTV) { web?.evaluateJavascript(it, null) }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        player = PlayerLink(this) { toPage(it) }
        player.connect()
        NativeEvents.listener = { toPage(it) }
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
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

    override fun onResume() {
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

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val w = web
        if (w != null && w.canGoBack()) w.goBack() else moveTaskToBack(true)
    }

    /** A message for the web page (see window.__encoreNative in app.js). */
    /** The passkey sheet's answer, back to the page (passkey.js). */
    fun passkeyDone(id: String, result: JSONObject) {
        web?.evaluateJavascript("window.__passkeyDone&&window.__passkeyDone(${JSONObject.quote(id)},${JSONObject.quote(result.toString())})", null)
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
            setPadding(dp(28), dp(28), dp(28), dp(28))
        }
        fun text(s: String, size: Float, color: String) = TextView(this).apply {
            text = s
            textSize = size
            setTextColor(Color.parseColor(color))
            setPadding(0, 0, 0, dp(12))
        }
        box.addView(text("Encore", 32f, "#F1F1F3"))
        box.addView(text("Enter your Encore server's address, the one you open in Chrome (for example https://encore.your-tailnet.ts.net).", 15f, "#A8A8B0"))
        val field = EditText(this).apply {
            setText(Prefs.server(this@MainActivity) ?: "https://")
            setTextColor(Color.parseColor("#F1F1F3"))
            setHintTextColor(Color.parseColor("#6B6B73"))
            hint = "https://encore.your-tailnet.ts.net"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
            isSingleLine = true
        }
        box.addView(field, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        val status = text(error ?: "", 14f, "#FF6B76")
        val go = Button(this).apply { text = "Connect" }
        box.addView(go, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(12) })
        box.addView(status)
        val connect = {
            var url = field.text.toString().trim().trimEnd('/')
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
                        status.text = "Couldn't find Encore at $url. Check the address, and that this phone can reach it (Tailscale on, or the same Wi-Fi)."
                    }
                }
            }
        }
        go.setOnClickListener { connect() }
        field.setOnEditorActionListener { _, _, _ -> connect(); true }
        root.addView(box, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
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
                val u = Uri.parse(url ?: "")
                pageTrusted = u.scheme == origin.scheme && u.authority == origin.authority
            }

            override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                val u = Uri.parse(url ?: "")
                pageTrusted = u.scheme == origin.scheme && u.authority == origin.authority
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame && view.copyBackForwardList().size <= 1) {
                    showSetup("Couldn't open $server (${error.description}). Is the server running and reachable from this phone?")
                }
            }
        }
        w.setDownloadListener { url, ua, disposition, mime, _ ->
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
        root.addView(w, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        web = w
        w.loadUrl(server)
        Updater.maybeCheck(this)
        root.requestApplyInsets()
    }
}

package app.encore.tv

import android.content.Context
import android.net.Uri
import android.webkit.CookieManager
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.ResolvingDataSource
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** (From the Encore music app.) Talking to the Encore server with the profile the app is signed in as (the WebView's cookie). */
object Http {
    val userAgent = "EncoreTVAndroid/${BuildConfig.VERSION_NAME}"

    fun cookie(url: String): String? = try {
        CookieManager.getInstance().getCookie(url)
    } catch (e: Exception) {
        null
    }

    /** Song streams: YouTube lookups can take a while on the server, so be patient. */
    @UnstableApi
    fun dataSourceFactory(): DataSource.Factory {
        val http = DefaultHttpDataSource.Factory()
            .setUserAgent(userAgent)
            .setConnectTimeoutMs(20_000)
            .setReadTimeoutMs(60_000)
            .setAllowCrossProtocolRedirects(true)
        return ResolvingDataSource.Factory(http) { spec ->
            val c = cookie(spec.uri.toString())
            if (c.isNullOrEmpty()) spec else spec.withAdditionalHeaders(mapOf("Cookie" to c))
        }
    }

    fun getJson(context: Context, path: String): JSONObject {
        val base = Prefs.server(context) ?: throw IOException("No server set")
        val conn = URL(base + path).openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            conn.setRequestProperty("Accept", "application/json")
            conn.setRequestProperty("User-Agent", userAgent)
            cookie(base)?.let { conn.setRequestProperty("Cookie", it) }
            val code = conn.responseCode
            if (code !in 200..299) throw IOException(if (code == 401) "Open Encore TV and sign in" else "HTTP $code")
            return JSONObject(conn.inputStream.bufferedReader().use { it.readText() })
        } finally {
            conn.disconnect()
        }
    }

    /** Which Encore site is at this address: "tv", "music", or null when it isn't Encore at all. */
    fun site(base: String): String? = try {
        val conn = URL("$base/healthz").openConnection() as HttpURLConnection
        conn.connectTimeout = 10_000
        conn.readTimeout = 10_000
        try {
            val o = if (conn.responseCode == 200) JSONObject(conn.inputStream.bufferedReader().use { it.readText() }) else null
            if (o?.optBoolean("ok") == true) o.optString("site", "music") else null
        } finally {
            conn.disconnect()
        }
    } catch (e: Exception) {
        null
    }

    fun enc(s: String): String = Uri.encode(s)
}

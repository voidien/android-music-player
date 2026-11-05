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
            // a phone that changed networks leaves dead connections: notice in 20 s, not a minute
            // (not less: the server's first answer can wait on a fresh YouTube lookup)
            .setConnectTimeoutMs(15_000)
            .setReadTimeoutMs(20_000)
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

    /** A small JSON POST with the profile's cookie (a notification's Yes / No): the answer, or an IOException. */
    fun postJson(context: Context, path: String, body: JSONObject): JSONObject {
        val base = Prefs.server(context) ?: throw IOException("No server set")
        val conn = URL(base + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = "POST"
            conn.doOutput = true
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            conn.setRequestProperty("Content-Type", "application/json")
            conn.setRequestProperty("Accept", "application/json")
            conn.setRequestProperty("User-Agent", userAgent)
            cookie(base)?.let { conn.setRequestProperty("Cookie", it) }
            conn.outputStream.use { it.write(body.toString().toByteArray()) }
            val code = conn.responseCode
            if (code !in 200..299) throw IOException(if (code == 401) "sign in again" else "HTTP $code")
            return JSONObject(conn.inputStream.bufferedReader().use { it.readText() })
        } finally {
            conn.disconnect()
        }
    }

    /** A small file from the server (preview picture sheets), with the profile's cookie. */
    fun getBytes(context: Context, path: String, max: Int = 2_000_000): ByteArray {
        val base = Prefs.server(context) ?: throw IOException("No server set")
        val conn = URL(base + path).openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            conn.setRequestProperty("User-Agent", userAgent)
            cookie(base)?.let { conn.setRequestProperty("Cookie", it) }
            if (conn.responseCode !in 200..299) throw IOException("HTTP ${conn.responseCode}")
            return conn.inputStream.use { input ->
                val out = java.io.ByteArrayOutputStream()
                val buf = ByteArray(16 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    if (out.size() > max) throw IOException("too big")
                }
                out.toByteArray()
            }
        } finally {
            conn.disconnect()
        }
    }

    /** Which Encore site is at this address: "tv", "music", or null when it isn't Encore at all. */
    fun site(base: String, timeoutMs: Int = 10_000): String? = try {
        val conn = URL("$base/healthz").openConnection() as HttpURLConnection
        conn.connectTimeout = timeoutMs
        conn.readTimeout = timeoutMs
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

package app.encore.android

import android.net.Uri
import android.os.Bundle
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import org.json.JSONObject

/** Songs as the phone's player sees them. Each one carries Encore's own description of it. */
object Tracks {
    const val TRACK = "encore.track"

    /** YouTube's own cover art (public, so Android Auto can load it), at a useful size. */
    fun bigArt(thumb: String?): String? {
        if (thumb.isNullOrEmpty()) return null
        return thumb.replace(Regex("=w\\d+-h\\d+[^/]*$"), "=w544-h544-l90-rj")
            .replace(Regex("/(default|mqdefault|hqdefault|sddefault)\\.jpg"), "/hqdefault.jpg")
    }

    fun artists(t: JSONObject): String {
        val a = t.optJSONArray("artists") ?: return ""
        return (0 until a.length()).mapNotNull { a.optJSONObject(it)?.optString("name")?.takeIf { n -> n.isNotEmpty() } }
            .joinToString(", ")
    }

    fun streamUrl(base: String, id: String) = "$base/api/stream/${Http.enc(id)}?q=opus"

    fun build(
        id: String, url: String, title: String, artist: String, album: String,
        art: String?, durationSec: Long, track: String?, mediaId: String = id,
    ): MediaItem {
        val extras = Bundle()
        if (track != null) extras.putString(TRACK, track)
        val meta = MediaMetadata.Builder()
            .setTitle(title)
            .setArtist(artist)
            .setAlbumTitle(album.ifEmpty { null })
            .setArtworkUri(art?.let { Uri.parse(it) })
            .setDurationMs(if (durationSec > 0) durationSec * 1000 else null)
            .setIsPlayable(true)
            .setIsBrowsable(false)
            .setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC)
            .setExtras(extras)
            .build()
        return MediaItem.Builder()
            .setMediaId(mediaId)
            .setUri(url)
            .setRequestMetadata(MediaItem.RequestMetadata.Builder().setMediaUri(Uri.parse(url)).build())
            .setMediaMetadata(meta)
            .build()
    }

    /** A song handed over by the web page (see NativeAudio in app.js). */
    fun fromPage(o: JSONObject): MediaItem {
        val track = o.optString("track").takeIf { it.isNotEmpty() }
        val thumb = track?.let { runCatching { JSONObject(it).optString("thumb") }.getOrNull() }
        return build(
            o.getString("id"), o.getString("url"), o.optString("title"), o.optString("artist"),
            o.optString("album"), bigArt(thumb), o.optLong("duration"), track,
        )
    }

    /** A song from the server's API (Android Auto lists). */
    fun fromApi(base: String, t: JSONObject, mediaId: String? = null): MediaItem? {
        val id = t.optString("id").takeIf { it.isNotEmpty() } ?: return null
        val copy = JSONObject(t.toString()).apply { remove("_savedAt") }
        return build(
            id, streamUrl(base, id), t.optString("title"), artists(t),
            t.optJSONObject("album")?.optString("name") ?: "", bigArt(t.optString("thumb")),
            t.optLong("duration"), copy.toString(), mediaId ?: id,
        )
    }

    /** Encore's description of a queued song, for the web page. */
    fun trackOf(item: MediaItem): JSONObject? =
        item.mediaMetadata.extras?.getString(TRACK)?.let { runCatching { JSONObject(it) }.getOrNull() }
}

package app.encore.tv

import android.annotation.SuppressLint
import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Log
import androidx.tvprovider.media.tv.TvContractCompat
import androidx.tvprovider.media.tv.WatchNextProgram
import org.json.JSONArray
import java.util.concurrent.Executors

/**
 * The TV's own Continue watching (the owner's idea, 2026-11-04): what you were watching in Encore TV, on the box's home
 * screen (Android TV's Play Next row; Google TV shows it in Continue watching), so it picks back up without opening
 * Encore first. The page sends Home's Continue watching ([Bridge.setWatchNext]); each card opens Encore TV on it
 * (`<server>/#/play/…` or `#/watch/…`, the app's own site). Only on TVs. A card you take off the row there stays off.
 */
object WatchNext {
    private const val TAG = "EncoreTV"
    private val io = Executors.newSingleThreadExecutor()
    private const val PREFS = "watchnext"   // our card ids -> the row ids Android gave them

    /** [{id, kind: movie|episode|video, title, sub, art (a public picture), pos, dur (seconds), at (when, seconds),
     *  season, episode, link (the page's address after the server's)}], newest first. */
    fun set(ctx: Context, json: String) {
        val app = ctx.applicationContext
        io.execute { runCatching { update(app, JSONArray(json)) }.onFailure { Log.w(TAG, "watch next", it) } }
    }

    @SuppressLint("RestrictedApi")
    private fun update(ctx: Context, items: JSONArray) {
        val server = Prefs.server(ctx)?.trimEnd('/') ?: return
        val sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val known = sp.all.mapNotNull { (k, v) -> (v as? Long)?.let { k to it } }.toMap()
        val keep = mutableMapOf<String, Long>()
        for (i in 0 until minOf(items.length(), 20)) {
            val o = items.optJSONObject(i) ?: continue
            val id = o.optString("id").takeIf { it.isNotEmpty() } ?: continue
            val link = o.optString("link").takeIf { it.startsWith("#/") } ?: continue
            val row = known[id]
            if (row != null && removedByYou(ctx, row)) { keep[id] = row; continue }   // (taken off the row there: it stays off)
            val open = Intent(ctx, MainActivity::class.java).setAction(Intent.ACTION_VIEW).setData(Uri.parse("$server/$link"))
            val b = WatchNextProgram.Builder()
                .setType(when (o.optString("kind")) {
                    "movie" -> TvContractCompat.PreviewPrograms.TYPE_MOVIE
                    "episode" -> TvContractCompat.PreviewPrograms.TYPE_TV_EPISODE
                    else -> TvContractCompat.PreviewPrograms.TYPE_CLIP
                })
                .setWatchNextType(if (o.optDouble("pos", 0.0) > 0) TvContractCompat.WatchNextPrograms.WATCH_NEXT_TYPE_CONTINUE
                    else TvContractCompat.WatchNextPrograms.WATCH_NEXT_TYPE_NEXT)
                .setLastEngagementTimeUtcMillis((o.optDouble("at", System.currentTimeMillis() / 1000.0) * 1000).toLong())
                .setTitle(o.optString("title"))
                .setDescription(o.optString("sub").takeIf { it.isNotEmpty() })
                .setPosterArtAspectRatio(TvContractCompat.PreviewPrograms.ASPECT_RATIO_16_9)
                .setIntentUri(Uri.parse(open.toUri(Intent.URI_INTENT_SCHEME)))
                .setInternalProviderId(id)
            o.optString("art").takeIf { it.startsWith("https://") }?.let { b.setPosterArtUri(Uri.parse(it)) }
            o.optString("episodeTitle").takeIf { it.isNotEmpty() }?.let { b.setEpisodeTitle(it) }
            if (o.has("season") && !o.isNull("season")) b.setSeasonNumber(o.optInt("season"))
            if (o.has("episode") && !o.isNull("episode")) b.setEpisodeNumber(o.optInt("episode"))
            val dur = (o.optDouble("dur", 0.0) * 1000).toLong()
            if (dur > 0) b.setDurationMillis(dur.toInt())
            val pos = (o.optDouble("pos", 0.0) * 1000).toLong()
            if (pos > 0) b.setLastPlaybackPositionMillis(pos.toInt())
            val values = b.build().toContentValues()
            val updated = row != null && runCatching {
                ctx.contentResolver.update(TvContractCompat.buildWatchNextProgramUri(row), values, null, null) > 0
            }.getOrDefault(false)
            if (updated) { keep[id] = row!!; continue }
            val uri = runCatching { ctx.contentResolver.insert(TvContractCompat.WatchNextPrograms.CONTENT_URI, values) }.getOrNull() ?: continue
            keep[id] = ContentUris.parseId(uri)
        }
        for ((id, row) in known) if (id !in keep) {   // (gone from Continue watching: off the row too)
            runCatching { ctx.contentResolver.delete(TvContractCompat.buildWatchNextProgramUri(row), null, null) }
        }
        sp.edit().clear().apply { keep.forEach { (k, v) -> putLong(k, v) } }.apply()
    }

    /** The row's card was taken off by you on the home screen (Android marks it not browsable). */
    private fun removedByYou(ctx: Context, row: Long): Boolean = runCatching {
        ctx.contentResolver.query(TvContractCompat.buildWatchNextProgramUri(row), arrayOf(TvContractCompat.WatchNextPrograms.COLUMN_BROWSABLE),
            null, null, null)?.use { c -> c.moveToFirst() && c.getInt(0) == 0 } ?: false
    }.getOrDefault(false)
}

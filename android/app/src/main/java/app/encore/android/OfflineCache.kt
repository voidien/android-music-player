package app.encore.android

import android.content.Context
import android.net.Uri
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.database.StandaloneDatabaseProvider
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.cache.CacheDataSource
import androidx.media3.datasource.cache.CacheKeyFactory
import androidx.media3.datasource.cache.CacheWriter
import androidx.media3.datasource.cache.ContentMetadata
import androidx.media3.datasource.cache.NoOpCacheEvictor
import androidx.media3.datasource.cache.SimpleCache
import java.io.File

/**
 * Songs saved on this phone ("Save to this device"). They are kept under the song's address
 * without the quality setting, so the player finds them whichever way it asks.
 */
@UnstableApi
object OfflineCache {
    @Volatile
    private var cache: SimpleCache? = null

    fun get(c: Context): SimpleCache = cache ?: synchronized(this) {
        cache ?: SimpleCache(
            File(c.applicationContext.filesDir, "songs"), NoOpCacheEvictor(),
            StandaloneDatabaseProvider(c.applicationContext),
        ).also { cache = it }
    }

    fun key(uri: Uri): String = uri.path ?: uri.toString()

    val keyFactory = CacheKeyFactory { spec -> key(spec.uri) }

    /** Plays saved songs from the phone, everything else from the server. */
    fun playbackFactory(c: Context): CacheDataSource.Factory = CacheDataSource.Factory()
        .setCache(get(c))
        .setCacheKeyFactory(keyFactory)
        .setUpstreamDataSourceFactory(Http.dataSourceFactory())
        .setCacheWriteDataSinkFactory(null)
        .setFlags(CacheDataSource.FLAG_IGNORE_CACHE_ON_ERROR)

    fun isCached(c: Context, url: String): Boolean {
        val k = key(Uri.parse(url))
        val cache = get(c)
        val len = ContentMetadata.getContentLength(cache.getContentMetadata(k))
        return len > 0 && cache.isCached(k, 0, len)
    }

    /** Download a whole song into the phone. Returns its size in bytes. */
    fun save(c: Context, url: String): Long {
        val uri = Uri.parse(url)
        val k = key(uri)
        val ds = CacheDataSource.Factory()
            .setCache(get(c))
            .setCacheKeyFactory(keyFactory)
            .setUpstreamDataSourceFactory(Http.dataSourceFactory())
            .createDataSource()
        try {
            CacheWriter(ds, DataSpec.Builder().setUri(uri).setKey(k).build(), null, null).cache()
        } catch (e: Exception) {
            runCatching { get(c).removeResource(k) }
            throw e
        }
        return get(c).getCachedBytes(k, 0, C.LENGTH_UNSET.toLong())
    }

    fun remove(c: Context, url: String) = get(c).removeResource(key(Uri.parse(url)))

    fun removeAll(c: Context) {
        val cache = get(c)
        for (k in cache.keys.toList()) cache.removeResource(k)
    }
}

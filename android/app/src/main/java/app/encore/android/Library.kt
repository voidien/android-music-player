package app.encore.android

import android.content.Context
import android.net.Uri
import android.os.Bundle
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.LibraryResult
import androidx.media3.session.MediaLibraryService.LibraryParams
import androidx.media3.session.MediaLibraryService.MediaLibrarySession
import androidx.media3.session.MediaSession
import androidx.media3.session.SessionCommands
import com.google.common.collect.ImmutableList
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import com.google.common.util.concurrent.MoreExecutors
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

/**
 * What Android Auto (and other media browsers) can browse: Home, liked songs, playlists,
 * recently played and the songs saved on this phone. Picking a song plays that list from there.
 *
 * Ids: folders are "home", "home:3", "liked", "playlists", "pl:12", "ytpl:PL…", "album:MPRE…",
 * "artist:UC…", "history", "saved"; a song is "t|<folder>|<videoId>".
 */
@UnstableApi
class Library(private val context: Context) : MediaLibrarySession.Callback {
    private val pool = MoreExecutors.listeningDecorator(Executors.newFixedThreadPool(3))
    private val lists = ConcurrentHashMap<String, List<JSONObject>>()   // folder -> its songs, as last listed
    private var homeRows: List<JSONObject> = emptyList()
    private val searches = ConcurrentHashMap<String, List<JSONObject>>()

    private fun base() = Prefs.server(context) ?: ""

    /** Only songs from your own Encore server (another app can't make the player fetch anything else). */
    private fun fromServer(uri: Uri?): Boolean {
        val b = Uri.parse(base())
        return uri != null && b.authority != null && uri.scheme.equals(b.scheme, true) &&
            uri.authority.equals(b.authority, true) && (uri.path ?: "").startsWith("/api/stream/")
    }

    /** Encore's own page hands over songs with their addresses already set. */
    private fun ownSongs(controller: MediaSession.ControllerInfo, items: List<MediaItem>) =
        items.all { it.requestMetadata.mediaUri != null } &&
            (controller.packageName == context.packageName || items.all { fromServer(it.requestMetadata.mediaUri) })

    /**
     * Encore itself, the system (notification, lock screen, Bluetooth), Android Auto and the Assistant
     * get everything. Any other app may only pause / skip, like with any music app: it can't list
     * your library or history, or queue up songs.
     */
    override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult {
        // "trusted" alone also covers any app with notification access: only the phone's own (system) apps count
        if (controller.packageName == context.packageName || (controller.isTrusted && isSystemApp(controller.packageName)) ||
            controller.packageName in TRUSTED
        ) {
            return super.onConnect(session, controller)
        }
        val player = Player.Commands.Builder().addAll(
            Player.COMMAND_PLAY_PAUSE, Player.COMMAND_STOP,
            Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
            Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
            Player.COMMAND_GET_CURRENT_MEDIA_ITEM, Player.COMMAND_GET_METADATA,
        ).build()
        return MediaSession.ConnectionResult.AcceptedResultBuilder(session)
            .setAvailableSessionCommands(SessionCommands.EMPTY)
            .setAvailablePlayerCommands(player)
            .build()
    }

    /** Preinstalled on the phone (Bluetooth, the system's own media controls…). An app that connects is visible to us. */
    private fun isSystemApp(pkg: String) = runCatching {
        (context.packageManager.getApplicationInfo(pkg, 0).flags and android.content.pm.ApplicationInfo.FLAG_SYSTEM) != 0
    }.getOrDefault(false)

    companion object {
        private val TRUSTED = setOf(
            "com.google.android.projection.gearhead",       // Android Auto
            "com.google.android.carassistant",
            "com.google.android.googlequicksearchbox",      // Assistant
            "com.google.android.wearable.app",              // Wear OS
            "com.android.car.media",                        // cars with Android built in
            "com.android.systemui",
        )
    }

    private fun folder(id: String, title: String, sub: String? = null, art: String? = null, playable: Boolean = false) =
        MediaItem.Builder()
            .setMediaId(id)
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(title)
                    .setSubtitle(sub)
                    .setArtworkUri(Tracks.bigArt(art)?.let { Uri.parse(it) })
                    .setIsBrowsable(true)
                    .setIsPlayable(playable)
                    .setMediaType(MediaMetadata.MEDIA_TYPE_FOLDER_MIXED)
                    .build(),
            )
            .build()

    private fun song(folderId: String, t: JSONObject): MediaItem? =
        Tracks.fromApi(base(), t, "t|$folderId|${t.optString("id")}")

    private fun arr(a: JSONArray?): List<JSONObject> =
        if (a == null) emptyList() else (0 until a.length()).mapNotNull { a.optJSONObject(it) }

    /** A song: home rows mark them "track"; lists (likes, history, playlists) are all songs, with or without a duration. */
    private fun isTrack(o: JSONObject) = o.optString("type").let { it == "track" || it.isEmpty() } && o.optString("id").isNotEmpty()

    override fun onGetLibraryRoot(
        session: MediaLibrarySession, browser: MediaSession.ControllerInfo, params: LibraryParams?,
    ): ListenableFuture<LibraryResult<MediaItem>> {
        val extras = Bundle().apply {
            putBoolean("android.media.browse.SEARCH_SUPPORTED", true)
            // show songs as a list, folders as a grid
            putInt("android.media.browse.CONTENT_STYLE_BROWSABLE_HINT", 2)
            putInt("android.media.browse.CONTENT_STYLE_PLAYABLE_HINT", 1)
        }
        return Futures.immediateFuture(
            LibraryResult.ofItem(folder("root", "Encore"), LibraryParams.Builder().setExtras(extras).build()),
        )
    }

    override fun onGetItem(
        session: MediaLibrarySession, browser: MediaSession.ControllerInfo, mediaId: String,
    ): ListenableFuture<LibraryResult<MediaItem>> {
        if (mediaId.startsWith("t|")) {
            val (f, vid) = mediaId.removePrefix("t|").let { it.substringBefore('|') to it.substringAfter('|') }
            val t = lists[f]?.firstOrNull { it.optString("id") == vid }
            val item = t?.let { song(f, it) }
            if (item != null) return Futures.immediateFuture(LibraryResult.ofItem(item, null))
        }
        return Futures.immediateFuture(LibraryResult.ofError(LibraryResult.RESULT_ERROR_BAD_VALUE))
    }

    override fun onGetChildren(
        session: MediaLibrarySession, browser: MediaSession.ControllerInfo, parentId: String,
        page: Int, pageSize: Int, params: LibraryParams?,
    ): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> = pool.submit<LibraryResult<ImmutableList<MediaItem>>> {
        try {
            val items = children(parentId)
            val from = (page * pageSize).coerceAtMost(items.size)
            val to = if (pageSize <= 0) items.size else (from + pageSize).coerceAtMost(items.size)
            LibraryResult.ofItemList(ImmutableList.copyOf(items.subList(from, to)), params)
        } catch (e: Exception) {
            LibraryResult.ofError(LibraryResult.RESULT_ERROR_IO)
        }
    }

    private fun children(id: String): List<MediaItem> {
        if (id == "root") {
            return listOf(
                folder("home", "Home"),
                folder("liked", "Liked songs"),
                folder("playlists", "Playlists"),
                folder("history", "Recently played"),
                folder("saved", "On this phone"),
            )
        }
        if (id == "home") {
            homeRows = arr(Http.getJson(context, "/api/home").optJSONArray("sections"))
            return homeRows.mapIndexed { i, row ->
                val first = row.optJSONArray("items")?.optJSONObject(0)
                folder("home:$i", row.optString("title").ifEmpty { "More" }, art = first?.optString("thumb"))
            }
        }
        if (id.startsWith("home:")) {
            if (homeRows.isEmpty()) homeRows = arr(Http.getJson(context, "/api/home").optJSONArray("sections"))
            val row = homeRows.getOrNull(id.removePrefix("home:").toIntOrNull() ?: -1) ?: return emptyList()
            val cards = arr(row.optJSONArray("items"))
            val songs = cards.filter { isTrack(it) }
            lists[id] = songs
            return cards.mapNotNull { c ->
                when (c.optString("type")) {
                    "album" -> folder("album:${c.optString("id")}", c.optString("title"), c.optString("subtitle"), c.optString("thumb"))
                    "playlist" -> folder("ytpl:${c.optString("id")}", c.optString("title"), c.optString("subtitle"), c.optString("thumb"))
                    "artist" -> folder("artist:${c.optString("id")}", c.optString("title"), c.optString("subtitle"), c.optString("thumb"))
                    else -> if (isTrack(c)) song(id, c) else null
                }
            }
        }
        if (id == "playlists") {
            val mine = arr(Http.getJson(context, "/api/playlists").optJSONArray("playlists")).map {
                folder("pl:${it.optInt("id")}", it.optString("name"), "${it.optInt("count")} songs", it.optString("thumb"))
            }
            val yt = runCatching {
                val lib = Http.getJson(context, "/api/youtube/library")
                arr(lib.optJSONArray("playlists")).map {
                    folder("ytpl:${it.optString("id")}", it.optString("title"), it.optString("subtitle"), it.optString("thumb"))
                }
            }.getOrDefault(emptyList())
            return mine + yt
        }
        val songs: List<JSONObject> = when {
            id == "liked" -> arr(Http.getJson(context, "/api/likes").optJSONArray("tracks"))
            id == "history" -> arr(Http.getJson(context, "/api/history").optJSONArray("tracks"))
            id == "saved" -> Prefs.saved(context)
            id.startsWith("pl:") -> arr(Http.getJson(context, "/api/playlists/${id.removePrefix("pl:")}").optJSONArray("tracks"))
            id.startsWith("ytpl:") -> arr(Http.getJson(context, "/api/playlist/${Http.enc(id.removePrefix("ytpl:"))}").optJSONArray("tracks"))
            id.startsWith("album:") -> arr(Http.getJson(context, "/api/album/${Http.enc(id.removePrefix("album:"))}").optJSONArray("tracks"))
            id.startsWith("artist:") -> arr(Http.getJson(context, "/api/artist/${Http.enc(id.removePrefix("artist:"))}").optJSONArray("songs"))
            else -> emptyList()
        }
        lists[id] = songs
        return songs.mapNotNull { song(id, it) }
    }

    override fun onSearch(
        session: MediaLibrarySession, browser: MediaSession.ControllerInfo, query: String, params: LibraryParams?,
    ): ListenableFuture<LibraryResult<Void>> = pool.submit<LibraryResult<Void>> {
        val found = runCatching {
            arr(Http.getJson(context, "/api/search?q=${Http.enc(query)}&f=songs").optJSONArray("results")).filter { isTrack(it) }
        }.getOrDefault(emptyList())
        searches[query] = found
        lists["search"] = found
        session.notifySearchResultChanged(browser, query, found.size, params)
        LibraryResult.ofVoid()
    }

    override fun onGetSearchResult(
        session: MediaLibrarySession, browser: MediaSession.ControllerInfo, query: String,
        page: Int, pageSize: Int, params: LibraryParams?,
    ): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> {
        val found = searches[query] ?: emptyList()
        lists["search"] = found
        val items = found.mapNotNull { song("search", it) }
        val from = (page * pageSize).coerceAtMost(items.size)
        val to = if (pageSize <= 0) items.size else (from + pageSize).coerceAtMost(items.size)
        return Futures.immediateFuture(LibraryResult.ofItemList(ImmutableList.copyOf(items.subList(from, to)), params))
    }

    /** Songs coming from the app itself already know where to play from. */
    override fun onAddMediaItems(
        mediaSession: MediaSession, controller: MediaSession.ControllerInfo, mediaItems: MutableList<MediaItem>,
    ): ListenableFuture<MutableList<MediaItem>> {
        if (ownSongs(controller, mediaItems)) {
            return Futures.immediateFuture(mediaItems.map { restore(it) }.toMutableList())
        }
        return pool.submit<MutableList<MediaItem>> { mediaItems.flatMap { resolve(it).first }.toMutableList() }
    }

    /** The car (or Assistant) picked something: play that list from the chosen song. */
    override fun onSetMediaItems(
        mediaSession: MediaSession, controller: MediaSession.ControllerInfo, mediaItems: MutableList<MediaItem>,
        startIndex: Int, startPositionMs: Long,
    ): ListenableFuture<MediaSession.MediaItemsWithStartPosition> {
        if (ownSongs(controller, mediaItems)) {
            return Futures.immediateFuture(
                MediaSession.MediaItemsWithStartPosition(mediaItems.map { restore(it) }, startIndex, startPositionMs),
            )
        }
        return pool.submit<MediaSession.MediaItemsWithStartPosition> {
            val (items, start) = if (mediaItems.size == 1) resolve(mediaItems[0])
            else mediaItems.flatMap { resolve(it).first } to startIndex.coerceAtLeast(0)
            val tracks = JSONArray()
            items.forEach { tracks.put(Tracks.trackOf(it) ?: JSONObject.NULL) }
            NativeEvents.command("queue") { put("tracks", tracks).put("index", start) }
            MediaSession.MediaItemsWithStartPosition(items.map { restore(it) }, start, 0)
        }
    }

    /** Play on headphones, Bluetooth or in the car after Encore was closed (or the phone restarted): what was last playing, where it was. */
    override fun onPlaybackResumption(
        mediaSession: MediaSession, controller: MediaSession.ControllerInfo,
    ): ListenableFuture<MediaSession.MediaItemsWithStartPosition> {
        val q = Prefs.lastQueue(context)
        val songs = q?.optJSONArray("songs")
        val items = if (songs == null) emptyList() else (0 until songs.length()).mapNotNull { i ->
            songs.optJSONObject(i)?.takeIf { it.optString("url").isNotEmpty() }?.let { runCatching { Tracks.fromPage(it) }.getOrNull() }
        }.filter { fromServer(it.requestMetadata.mediaUri) }   // (only songs from your own server, as everywhere)
        if (items.isEmpty()) return Futures.immediateFailedFuture(UnsupportedOperationException("nothing to resume"))
        return Futures.immediateFuture(MediaSession.MediaItemsWithStartPosition(items.map { restore(it) }, 0, q?.optLong("pos") ?: 0L))
    }

    private fun restore(item: MediaItem): MediaItem {
        val uri = item.requestMetadata.mediaUri ?: item.localConfiguration?.uri ?: return item
        return item.buildUpon().setUri(uri).build()
    }

    /** A song id from the browse tree -> the whole list it was in, starting at it. */
    private fun resolve(item: MediaItem): Pair<List<MediaItem>, Int> {
        val id = item.mediaId
        val b = base()
        if (id.startsWith("t|")) {
            val f = id.removePrefix("t|").substringBefore('|')
            val vid = id.substringAfterLast('|')
            val songs = lists[f] ?: runCatching { children(f); lists[f] }.getOrNull() ?: emptyList()
            val items = songs.mapNotNull { Tracks.fromApi(b, it) }
            val at = items.indexOfFirst { it.mediaId == vid }
            if (at >= 0) return items to at
            return listOfNotNull(Tracks.build(vid, Tracks.streamUrl(b, vid), item.mediaMetadata.title?.toString() ?: "", "", "", null, 0, null)) to 0
        }
        // a folder played as a whole ("play liked songs")
        if (!id.contains('|')) {
            runCatching { children(id) }
            val items = (lists[id] ?: emptyList()).mapNotNull { Tracks.fromApi(b, it) }
            if (items.isNotEmpty()) return items to 0
        }
        // "play <something>" by voice
        val q = item.requestMetadata.searchQuery ?: item.mediaMetadata.title?.toString()
        if (!q.isNullOrBlank()) {
            val found = runCatching {
                arr(Http.getJson(context, "/api/search?q=${Http.enc(q)}&f=songs").optJSONArray("results")).filter { isTrack(it) }
            }.getOrDefault(emptyList())
            val items = found.mapNotNull { Tracks.fromApi(b, it) }
            if (items.isNotEmpty()) return items to 0
        }
        return emptyList<MediaItem>() to 0
    }
}

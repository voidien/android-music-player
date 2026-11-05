package app.encore.tv

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.MoreExecutors
import org.json.JSONObject

/** A sound track's name that says it's an audio description (for the blind) or a commentary: not one to start with. */
private val SPECIAL_WORDS = Regex("(?i)\\b(descriptive|description|described|narrat(ed|ion)|commentary|visually impaired)\\b")

/**
 * The app's connection to PlaybackService (adapted from the Encore music app). Turns the web
 * page's requests into player calls, and the player's state into messages for the page.
 */
@UnstableApi
class PlayerLink(private val context: Context, private val send: (JSONObject) -> Unit) {
    var controller: MediaController? = null
        private set
    private val pending = mutableListOf<(MediaController) -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    private var released = false
    private var attempts = 0
    private var endedSent: String? = null

    /** The next one in a list or the queue (an album, a playlist), handed over by the page ahead of time: {after: the
     *  video now, item: what play() takes}. With the app out of sight the page may not get to it (the QA report's B1: an
     *  album behind the TV's home screen stopped after one track, and coming back played that one again), so the app
     *  starts it itself and tells the page ({type: "advanced", from, to}); on screen the page does it, as before. */
    private var nextUp: JSONObject? = null
    fun setNext(o: JSONObject?) { nextUp = o }

    /** Called when the controller is ready (MainActivity attaches the video view to it). */
    var onReady: ((MediaController) -> Unit)? = null

    /** Sound only: asked by the page, or because the app went out of sight. */
    private var audioOnlyAsked = false
    var hidden = false
        set(v) {
            field = v
            applyTracks()
            if (!v) report()
        }

    fun connect() {
        val token = SessionToken(context, ComponentName(context, PlaybackService::class.java))
        val future = MediaController.Builder(context, token).buildAsync()
        future.addListener({
            val c = runCatching { future.get() }.getOrNull()
            if (c == null) {
                // the player service didn't start (rare): try again rather than silently never playing
                android.util.Log.w("EncoreTV", "couldn't connect to the player (attempt ${attempts + 1})")
                if (!released && ++attempts < 5) main.postDelayed({ connect() }, 1_000L * attempts)
                return@addListener
            }
            attempts = 0
            if (released) {
                c.release()
                return@addListener
            }
            controller = c
            c.addListener(listener)
            onReady?.invoke(c)
            pending.toList().forEach { it(c) }
            pending.clear()
            report()
        }, MoreExecutors.directExecutor())
    }

    fun release() {
        released = true
        main.removeCallbacksAndMessages(null)
        controller?.removeListener(listener)
        controller?.release()
        controller = null
    }

    private fun with(f: (MediaController) -> Unit) {
        val c = controller
        if (c != null) f(c) else pending.add(f)
    }

    /** A video from the page: {id, kind: dash|hls|progressive, live, url, audio, title, channel, art, duration, startMs,
     *  mime (a movie's file from the profile's addon: "video/x-matroska", "video/mp4"…; ExoPlayer looks inside the file without it),
     *  and for a movie or an episode: subtitles [{id, lang, label, url (WebVTT)}] and
     *  tracks {audio: ["en", …] in order, subs: "smart" | "off" | a language, remember: {audio, text} picked for the show}}. */
    fun play(o: JSONObject) = with { c ->
        PlaybackService.instance?.takeIf { it.casting }?.castState(null)   // playing here again: the video player back first
        unfade(c)   // (the video before may have been fading out)
        Sound.forPlay(o.getString("id"), o.optJSONObject("sound"))   // (its Sound, before it's prepared: passthrough or not, at once)
        Sync.setSubsMs(o.optInt("subShift", 0))   // (this version's subtitle timing, as the page remembers it)
        val kind = o.optString("kind")
        val dash = kind == "dash"
        val live = o.optBoolean("live")
        val meta = MediaMetadata.Builder()
            .setTitle(o.optString("title").takeUnless { o.isNull("title") })
            .setArtist(o.optString("channel").takeUnless { o.isNull("channel") || it.isEmpty() })   // (a JSON null is "null" to optString)
            // (Android's now playing shows title, artist, album: none read "null" there, the QA report's m3)
            .setAlbumTitle(o.optString("album").takeUnless { o.isNull("album") || it.isEmpty() } ?: "Encore TV")
            .setArtworkUri(o.optString("art").takeIf { it.isNotEmpty() && !o.isNull("art") }?.let { Uri.parse(it) })
            .setDurationMs(o.optLong("duration").takeIf { it > 0 }?.let { it * 1000 })
            .setMediaType(MediaMetadata.MEDIA_TYPE_VIDEO)
            .setIsPlayable(true)
            .setIsBrowsable(false)
            // English sound borrowed from another version (the server's borrow.py), played next to this one's picture
            .apply { borrowedAudio(o)?.let { setExtras(BorrowingSourceFactory.extras(it)) } }
            .build()
        val builder = MediaItem.Builder()
            .setMediaId(o.getString("id"))
            .setUri(o.getString("url"))
            .setMimeType(if (dash) MimeTypes.APPLICATION_MPD else if (kind == "hls") MimeTypes.APPLICATION_M3U8
                else o.optString("mime").takeIf { it == MimeTypes.VIDEO_MATROSKA || it == MimeTypes.VIDEO_MP4 || it == MimeTypes.VIDEO_WEBM })
            .setMediaMetadata(meta)
        borrowedAudio(o)?.let { builder.setRequestMetadata(MediaItem.RequestMetadata.Builder().setExtras(BorrowingSourceFactory.extras(it)).build()) }
        // the Audio menu's offer of English from another version (none once it's borrowed)
        (context as? MainActivity)?.let { a -> runCatching { a.quality.tracks.lendOffer = o.optJSONObject("lend")?.optString("label")?.takeIf { it.isNotEmpty() } } }
        val subs = o.optJSONArray("subtitles")
        if (subs != null && subs.length() > 0) {   // the addon's subtitles, next to the file's own
            val list = mutableListOf<MediaItem.SubtitleConfiguration>()
            for (i in 0 until subs.length()) {
                val s = subs.optJSONObject(i) ?: continue
                val url = s.optString("url").takeIf { it.startsWith("http") } ?: continue
                list += MediaItem.SubtitleConfiguration.Builder(Uri.parse(url))
                    .setMimeType(MimeTypes.TEXT_VTT)
                    .setLanguage(s.optString("lang").takeIf { it.isNotEmpty() })
                    .setLabel(s.optString("label").takeIf { it.isNotEmpty() })
                    .setId(s.optString("id").takeIf { it.isNotEmpty() })
                    .build()
            }
            builder.setSubtitleConfigurations(list)
        }
        val item = builder.build()
        endedSent = null
        startTracks(c, o.getString("id"), o.optJSONObject("tracks"))
        // the picture on (unless sound only is wanted): an older copy of this screen may have left it off
        val off = audioOnlyAsked || hidden || audioOnlyChosen
        if (c.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_VIDEO) != off) {
            c.trackSelectionParameters = c.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, off).build()
        }
        if (live) c.setMediaItem(item) else c.setMediaItem(item, o.optLong("startMs").coerceAtLeast(0))   // live: from the live edge
        c.prepare()
        c.play()
    }

    /** The play plan's borrowed sound file ({borrowed: {audio}}, made absolute by the page), or null. */
    private fun borrowedAudio(o: JSONObject): String? =
        o.optJSONObject("borrowed")?.optString("audio")?.takeIf { it.startsWith("http") }

    /** Which audio and subtitles a movie or an episode starts with (YouTube videos: as Media3 picks, no subtitles: the
     *  page draws YouTube's captions). "smart": English audio when there is one; otherwise the original with English
     *  subtitles on (decided once the file's tracks are known, below). A show's own picks come first. */
    private var smartFor: String? = null

    /** A movie or an episode whose sound track is still to be checked: an audio-description or commentary track (some
     *  files mark one as the default) gives way to a plain one, in the same language when there is one. */
    private var plainFor: String? = null

    private fun startTracks(c: MediaController, id: String, t: JSONObject?) {
        smartFor = null
        plainFor = if (t != null) id else null
        val b = c.trackSelectionParameters.buildUpon().clearOverrides()
        if (t == null) {
            b.setPreferredAudioLanguages().setPreferredTextLanguages().setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
        } else {
            val remember = t.optJSONObject("remember")
            val audio = mutableListOf<String>()
            remember?.optString("audio")?.takeIf { it.isNotEmpty() }?.let { audio += it }
            t.optJSONArray("audio")?.let { a -> for (i in 0 until a.length()) a.optString(i).takeIf { it.isNotEmpty() }?.let { audio += it } }
            b.setPreferredAudioLanguages(*audio.distinct().toTypedArray())
            val text = remember?.optString("text")?.takeIf { it.isNotEmpty() } ?: t.optString("subs", "smart")
            when (text) {
                "off" -> b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                "smart" -> { b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true); smartFor = id }
                else -> b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false).setPreferredTextLanguages(text).setSelectUndeterminedTextLanguage(false)
            }
        }
        c.trackSelectionParameters = b.build()
    }

    private fun english(lang: String?) = lang != null && lang != C.LANGUAGE_UNDETERMINED && Util.normalizeLanguageCode(lang).startsWith("en")

    private fun special(f: Format): Boolean {
        if ((f.roleFlags and (C.ROLE_FLAG_DESCRIBES_VIDEO or C.ROLE_FLAG_COMMENTARY)) != 0) return true
        val label = f.label ?: return false
        return SPECIAL_WORDS.containsMatchIn(label) || Regex("\\bAD\\b").containsMatchIn(label)
    }

    private fun plainAudio(c: MediaController, tracks: Tracks) {
        val id = plainFor ?: return
        if (c.currentMediaItem?.mediaId != id) return
        val sel = tracks.groups.firstOrNull { it.type == C.TRACK_TYPE_AUDIO && it.isSelected } ?: return
        plainFor = null
        val i = (0 until sel.length).firstOrNull { sel.isTrackSelected(it) } ?: return
        val now = sel.getTrackFormat(i)
        if (!special(now)) return
        val lang = now.language?.let { Util.normalizeLanguageCode(it) }
        val plain = tracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }.flatMap { g -> (0 until g.length).map { g to it } }
            .filter { (g, k) -> g.isTrackSupported(k) && !special(g.getTrackFormat(k)) }
        val pick = plain.firstOrNull { (g, k) -> lang != null && g.getTrackFormat(k).language?.let { Util.normalizeLanguageCode(it) } == lang }
            ?: plain.firstOrNull() ?: return
        c.trackSelectionParameters = c.trackSelectionParameters.buildUpon()
            .setOverrideForType(TrackSelectionOverride(pick.first.mediaTrackGroup, pick.second)).build()
    }

    /** "smart": once the sound track is known: not English (and English subtitles there) -> English subtitles on. */
    private fun smartSubtitles(c: MediaController, tracks: Tracks) {
        val id = smartFor ?: return
        if (c.currentMediaItem?.mediaId != id) return
        val audio = tracks.groups.firstOrNull { it.type == C.TRACK_TYPE_AUDIO && it.isSelected } ?: return
        smartFor = null
        var lang: String? = null
        for (i in 0 until audio.length) if (audio.isTrackSelected(i)) lang = audio.getTrackFormat(i).language
        if (lang == null || lang == C.LANGUAGE_UNDETERMINED || english(lang)) return
        val englishText = tracks.groups.any { g -> g.type == C.TRACK_TYPE_TEXT && (0 until g.length).any { english(g.getTrackFormat(it).language) } }
        if (!englishText) return
        c.trackSelectionParameters = c.trackSelectionParameters.buildUpon()
            .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false).setPreferredTextLanguages("en").build()
    }

    fun resume() = with { c ->
        unfade(c)
        if (c.playbackState == Player.STATE_IDLE) c.prepare()
        if (c.playbackState == Player.STATE_ENDED) c.seekTo(0)
        c.play()
    }

    fun pause() = with { it.pause() }

    // the video before, while the page looks up the next one: its sound fades out over [ms], then it pauses
    private var fading: Runnable? = null
    fun fadeOut(ms: Long) = with { c ->
        fading?.let { main.removeCallbacks(it) }
        val t0 = SystemClock.uptimeMillis()
        val from = c.volume
        val step = object : Runnable {
            override fun run() {
                val k = ((SystemClock.uptimeMillis() - t0).toFloat() / ms.coerceAtLeast(1)).coerceIn(0f, 1f)
                c.volume = from * (1 - k)
                if (k < 1f) main.postDelayed(this, 40)
                else { fading = null; c.pause() }
            }
        }
        fading = step
        main.post(step)
    }

    /** The sleep timer's last [ms]: the sound fades out, then it pauses at full volume again (a press on play later
     *  isn't silent) and [then] runs (the screen goes black). [cancelSleep]: a press meanwhile, the sound back. */
    fun sleep(ms: Long, then: () -> Unit) = with { c ->
        fading?.let { main.removeCallbacks(it) }
        val t0 = SystemClock.uptimeMillis()
        val from = c.volume.takeIf { it > 0f } ?: 1f
        val step = object : Runnable {
            override fun run() {
                val k = ((SystemClock.uptimeMillis() - t0).toFloat() / ms.coerceAtLeast(1)).coerceIn(0f, 1f)
                c.volume = from * (1 - k) * (1 - k)   // (squared: it sounds like an even fade to the ear)
                if (k < 1f) main.postDelayed(this, 100)
                else { fading = null; c.pause(); c.volume = 1f; then() }
            }
        }
        fading = step
        main.post(step)
    }

    fun cancelSleep() = with { unfade(it) }

    private fun unfade(c: MediaController) {
        fading?.let { main.removeCallbacks(it) }
        fading = null
        if (c.volume != 1f) c.volume = 1f
    }
    fun seek(ms: Long) = with { it.seekTo(ms.coerceAtLeast(0)) }
    fun stop() = with {
        it.stop()
        it.clearMediaItems()
    }

    /** The quality asked for: 0 = automatic. */
    var quality = 0
        private set

    /** 0 = automatic (never bigger than the screen); otherwise the video height to stick to
     *  (720, 1080…), even a bigger one than the screen (1440p on a 1080p phone: sharper). */
    @Suppress("DEPRECATION")
    fun setQuality(height: Int) = with { c ->
        quality = height
        val b = c.trackSelectionParameters.buildUpon()
        if (height > 0) b.setMaxVideoSize(Int.MAX_VALUE, height).setMinVideoSize(0, height).clearViewportSizeConstraints()
        else b.clearVideoSizeConstraints().setMinVideoSize(0, 0).setViewportSizeToPhysicalDisplaySize(context, true)
        c.trackSelectionParameters = b.build()
    }

    /** Sound only, picked on the player (kept for the next videos too, until picked off again). */
    var audioOnlyChosen = false
        private set

    fun chooseAudioOnly(on: Boolean) {
        audioOnlyChosen = on
        applyTracks()
        report()
    }

    fun setAudioOnly(on: Boolean) {
        audioOnlyAsked = on
        applyTracks()
        report()
    }

    /** With no picture wanted, turn the video track off so it isn't downloaded at all. */
    private fun applyTracks() = with { c ->
        val off = audioOnlyAsked || hidden || audioOnlyChosen
        if (c.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_VIDEO) == off) return@with
        c.trackSelectionParameters = c.trackSelectionParameters.buildUpon().setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, off).build()
    }

    /** The video's tracks changed (another video, or its HDR copy): MainActivity's HDR brightness. */
    var onTracks: (() -> Unit)? = null

    /** Stats: how many times this video stopped to load while playing (not counting the start or a seek). */
    var stalls = 0
        private set
    private var readySeen = false
    private var seekAt = 0L

    private val listener = object : Player.Listener {
        override fun onEvents(player: Player, events: Player.Events) = report()

        override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
            stalls = 0
            readySeen = false
        }

        override fun onPositionDiscontinuity(oldPosition: Player.PositionInfo, newPosition: Player.PositionInfo, reason: Int) {
            if (reason == Player.DISCONTINUITY_REASON_SEEK) seekAt = SystemClock.elapsedRealtime()
        }

        override fun onPlaybackStateChanged(playbackState: Int) {
            if (playbackState == Player.STATE_READY) readySeen = true
            else if (playbackState == Player.STATE_BUFFERING && readySeen && controller?.playWhenReady == true &&
                SystemClock.elapsedRealtime() - seekAt > 2_000) stalls++
        }

        override fun onTracksChanged(tracks: Tracks) {
            controller?.let { plainAudio(it, tracks); smartSubtitles(it, tracks) }
            onTracks?.invoke()
        }

        override fun onPlayerError(error: PlaybackException) {
            val id = controller?.currentMediaItem?.mediaId ?: return
            val why = when (error.errorCode) {
                in 2000..2999 -> "Couldn't load the video from your server (${error.errorCodeName})"
                in 4000..4999 -> "This phone or TV can't decode this video (${error.errorCodeName})"
                else -> error.message ?: error.errorCodeName
            }
            send(JSONObject().put("type", "error").put("id", id).put("message", why))
        }
    }

    private val ticker = Runnable { report() }

    /** The player's state for the page: twice a second while playing on screen, every 20s otherwise. */
    private fun report() {
        main.removeCallbacks(ticker)
        val c = controller ?: return
        val item = c.currentMediaItem ?: return
        if (item.mediaId == "cast") return   // (casting: the session stands for the TV, not this phone's video)
        send(
            JSONObject()
                .put("type", "state")
                .put("id", item.mediaId)
                .put("pos", c.currentPosition / 1000.0)
                .put("dur", if (c.duration > 0) c.duration / 1000.0 else 0.0)
                // (stopped, the remote's Stop key: still "wants to play", but nothing plays; the page's corner player said Pause)
                .put("playing", c.playWhenReady && (c.playbackState == Player.STATE_READY || c.playbackState == Player.STATE_BUFFERING))
                .put("buffering", c.playbackState == Player.STATE_BUFFERING)
                .put("audioOnly", audioOnlyAsked),
        )
        if (c.playbackState == Player.STATE_ENDED && endedSent != item.mediaId) {
            endedSent = item.mediaId
            val n = nextUp?.takeIf { hidden && it.optString("after") == item.mediaId }?.optJSONObject("item")
            if (n != null && n.optString("id").isNotEmpty() && n.optString("url").isNotEmpty()) {
                nextUp = null
                play(n)
                send(JSONObject().put("type", "advanced").put("from", item.mediaId).put("to", n.getString("id")))
                return
            }
            send(JSONObject().put("type", "ended").put("id", item.mediaId))
        }
        if (c.isPlaying || c.playbackState == Player.STATE_BUFFERING) main.postDelayed(ticker, if (hidden) 20_000 else 500)
    }
}

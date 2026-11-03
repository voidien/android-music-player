package app.encore.tv

import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap

/**
 * What Sound is on now (the player's Sound button, or the page: it remembers the choice per show or movie, YouTube
 * apart), read by the audio processor on the player's thread. Set from the page with each video ([forPlay]) and when
 * it changes ([fromPage]); from the app's own Sound list with [pick] (the page is told, to remember it).
 */
@UnstableApi
object Sound {
    @Volatile var settings: SoundSettings = SoundSettings.OFF
        private set
    @Volatile var mediaId: String? = null
        private set
    /** The audio output's side (SoundSink): what it was handed last, and whether that went out as it is. */
    @Volatile var inputFormat: Format? = null
    @Volatile var passthroughNow = false
    /** Encoded kinds of sound the TV or receiver took as they are (seen by the output). */
    val bitstreamable: MutableSet<String> = ConcurrentHashMap.newKeySet()
    @Volatile var dsp: SoundDsp? = null
    /** Called on the main thread after a change (the controls redraw their "Sound: …" button). */
    var onChange: (() -> Unit)? = null

    private val decodable = ConcurrentHashMap<String, Boolean>()

    /** Can this device decode this kind of sound itself (not only pass it on)? */
    fun canDecode(mime: String): Boolean = decodable.getOrPut(mime) {
        val kinds = if (mime == MimeTypes.AUDIO_E_AC3_JOC) listOf(mime, MimeTypes.AUDIO_E_AC3) else listOf(mime)
        kinds.any { k -> runCatching { MediaCodecSelector.DEFAULT.getDecoderInfos(k, false, false).isNotEmpty() }.getOrDefault(false) }
    }

    fun parse(o: JSONObject?): SoundSettings = if (o == null) SoundSettings.OFF
        else SoundSettings.clean(o.optString("mode"), o.optInt("voice"), o.optInt("bass"), o.optInt("treble"), o.optString("even", "off"))

    fun toJson(s: SoundSettings): JSONObject = JSONObject().put("mode", s.mode).apply {
        if (s.mode == "custom") put("voice", s.voice).put("bass", s.bass).put("treble", s.treble).put("even", s.even)
    }

    /** A new video: its Sound, before the player prepares it (so the output decides passthrough or not at once). */
    fun forPlay(id: String, o: JSONObject?) {
        mediaId = id
        settings = parse(o)
        onChange?.invoke()
    }

    /** The page changed it (Sound picked on the page, or the Account default). */
    fun fromPage(o: JSONObject) {
        val id = o.optString("id")
        if (id.isNotEmpty() && mediaId != null && id != mediaId) return
        set(parse(o.optJSONObject("sound")))
    }

    /** Picked on the app's player: on now; [tell] passes it to the page (which remembers it for the show or movie). */
    fun pick(s: SoundSettings, tell: (JSONObject) -> Unit) {
        set(s)
        tell(JSONObject().put("type", "sound").put("id", mediaId ?: "").put("sound", toJson(s)))
    }

    /** Heard at once (Custom's steps); not remembered. */
    fun preview(s: SoundSettings) = set(s)

    private fun set(s: SoundSettings) {
        val was = settings.active
        settings = s
        if (was != s.active) PlaybackService.instance?.soundRouting()   // (Dolby / DTS: decoded here, or sent on as it is)
        onChange?.invoke()
    }

    /** What the button says. */
    fun short(s: SoundSettings = settings) = when (s.mode) {
        "even" -> "Even"; "dialogue" -> "Dialogue"; "night" -> "Night"; "custom" -> "Custom"; else -> "Off"
    }

    fun name(mode: String) = when (mode) {
        "even" -> "Even volume"; "dialogue" -> "Clear dialogue"; "night" -> "Night"; "custom" -> "Custom"; else -> "Off"
    }

    /** The kind of sound now playing, in words (Stats, the Sound list's note). */
    fun kindOf(mime: String?): String = when (mime) {
        MimeTypes.AUDIO_E_AC3_JOC -> "Dolby Atmos"
        MimeTypes.AUDIO_E_AC3 -> "Dolby Digital Plus"
        MimeTypes.AUDIO_AC3 -> "Dolby Digital"
        MimeTypes.AUDIO_TRUEHD -> "Dolby TrueHD"
        MimeTypes.AUDIO_DTS, MimeTypes.AUDIO_DTS_HD, MimeTypes.AUDIO_DTS_EXPRESS -> "DTS"
        else -> "sound"
    }

    /** Stats: "Night · decoding Dolby Digital Plus here (no passthrough while it's on) · level −22 dB, even-out +4.5 dB". */
    fun describe(selected: Format?): String {
        val s = settings
        val parts = mutableListOf(name(s.mode))
        val mime = selected?.sampleMimeType
        val encoded = mime != null && mime != MimeTypes.AUDIO_RAW && mime in bitstreamable
        when {
            passthroughNow -> parts += "${kindOf(inputFormat?.sampleMimeType)} goes to your TV or receiver as it is" +
                if (s.active) " (this device can't decode it: Sound can't change it)" else ""
            s.active && encoded -> parts += "decoding ${kindOf(mime)} here (no passthrough while it's on)"
        }
        val d = dsp
        if (s.active && d != null) parts += String.format(java.util.Locale.US, "level %.0f dB, even-out %+.1f dB", d.levelDb, d.gainDb)
        return parts.joinToString(" · ")
    }
}

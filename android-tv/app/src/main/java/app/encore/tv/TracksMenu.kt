package app.encore.tv

import android.app.AlertDialog
import android.widget.Toast
import androidx.media3.common.C
import androidx.media3.common.Format
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.util.Util
import org.json.JSONObject
import java.util.Locale

/**
 * A movie's or an episode's Audio & subtitles (the gear, or the big controls' button): the file's sound tracks
 * (language, codec, channels) and its subtitles plus the addon's (the page hands those over with the video). The pick
 * goes to the page too, which remembers it for the show.
 */
@UnstableApi
class TracksMenu(private val activity: MainActivity, private val player: () -> Player?, private val stats: () -> Unit) {
    private class Choice(val group: Tracks.Group, val index: Int, val name: String, val selected: Boolean)

    private fun lang(f: Format): String? =
        f.language?.takeIf { it.isNotEmpty() && it != C.LANGUAGE_UNDETERMINED }?.let { Util.normalizeLanguageCode(it) }

    private fun langName(code: String?): String {
        if (code == null) return "Unknown language"
        val name = Locale.forLanguageTag(code).getDisplayLanguage(Locale.ENGLISH)
        return if (name.isNullOrEmpty()) code else name
    }

    private fun audioName(f: Format): String {
        val channels = when (f.channelCount) {
            Format.NO_VALUE -> ""
            1 -> "mono"
            2 -> "stereo"
            6 -> "5.1"
            8 -> "7.1"
            else -> "${f.channelCount} channels"
        }
        val codec = when (f.sampleMimeType) {
            MimeTypes.AUDIO_E_AC3_JOC -> "Dolby Atmos"
            MimeTypes.AUDIO_E_AC3 -> "Dolby Digital Plus"
            MimeTypes.AUDIO_AC3 -> "Dolby Digital"
            MimeTypes.AUDIO_TRUEHD -> "TrueHD"
            MimeTypes.AUDIO_DTS, MimeTypes.AUDIO_DTS_HD, MimeTypes.AUDIO_DTS_EXPRESS -> "DTS"
            MimeTypes.AUDIO_AAC -> "AAC"
            MimeTypes.AUDIO_OPUS -> "Opus"
            MimeTypes.AUDIO_FLAC -> "FLAC"
            else -> ""
        }
        return listOf(langName(lang(f)), f.label ?: "", listOf(codec, channels).filter { it.isNotEmpty() }.joinToString(" "))
            .filter { it.isNotBlank() }.distinct().joinToString(" · ")
    }

    private fun textName(f: Format): String {
        val forced = (f.selectionFlags and C.SELECTION_FLAG_FORCED) != 0
        return listOf(langName(lang(f)), f.label ?: "", if (forced) "forced" else "").filter { it.isNotBlank() }.distinct().joinToString(" · ")
    }

    private fun choices(p: Player, type: Int): List<Choice> {
        val out = mutableListOf<Choice>()
        for (g in p.currentTracks.groups) {
            if (g.type != type) continue
            for (i in 0 until g.length) {
                if (!g.isTrackSupported(i)) continue
                val f = g.getTrackFormat(i)
                out += Choice(g, i, if (type == C.TRACK_TYPE_AUDIO) audioName(f) else textName(f), g.isTrackSelected(i))
            }
        }
        return out
    }

    fun open() {
        val p = player() ?: return
        val audio = choices(p, C.TRACK_TYPE_AUDIO)
        val text = choices(p, C.TRACK_TYPE_TEXT)
        val textOff = p.trackSelectionParameters.disabledTrackTypes.contains(C.TRACK_TYPE_TEXT)
        val a = audio.firstOrNull { it.selected }?.name ?: if (audio.isEmpty()) "none" else "automatic"
        val t = if (textOff) "Off" else text.firstOrNull { it.selected }?.name ?: "Off"
        val items = arrayOf("Audio: $a", "Subtitles: $t", "Picture size: " + (PictureSize.NAMES[activity.picture.mode] ?: "Fit"))
        AlertDialog.Builder(activity)
            .setTitle("Audio, subtitles & picture")
            .setItems(items) { d, which ->
                d.dismiss()
                when (which) {
                    0 -> pickAudio(audio)
                    1 -> pickText(text, textOff)
                    else -> pickPicture()
                }
            }
            .setNegativeButton("Stats") { _, _ -> stats() }
            .show()
    }

    private fun pickAudio(list: List<Choice>) {
        if (list.size < 2) {
            Toast.makeText(activity, if (list.isEmpty()) "This version has no sound track Encore can play here" else "This version has one sound track", Toast.LENGTH_SHORT).show()
            return
        }
        val checked = list.indexOfFirst { it.selected }
        AlertDialog.Builder(activity)
            .setTitle("Audio")
            .setSingleChoiceItems(list.map { it.name }.toTypedArray(), checked) { d, which ->
                d.dismiss()
                val p = player() ?: return@setSingleChoiceItems
                val c = list[which]
                p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
                    .setOverrideForType(TrackSelectionOverride(c.group.mediaTrackGroup, c.index))
                    .build()
                tell(lang(c.group.getTrackFormat(c.index)) ?: "", null)
            }
            .show()
    }

    private fun pickText(list: List<Choice>, off: Boolean) {
        if (list.isEmpty()) {
            Toast.makeText(activity, "No subtitles for this version", Toast.LENGTH_SHORT).show()
            return
        }
        val names = (listOf("Off") + list.map { it.name }).toTypedArray()
        val sel = list.indexOfFirst { it.selected }
        val checked = if (off || sel < 0) 0 else sel + 1
        AlertDialog.Builder(activity)
            .setTitle("Subtitles")
            .setSingleChoiceItems(names, checked) { d, which ->
                d.dismiss()
                val p = player() ?: return@setSingleChoiceItems
                val b = p.trackSelectionParameters.buildUpon()
                if (which == 0) {
                    b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                    p.trackSelectionParameters = b.build()
                    tell(null, "off")
                } else {
                    val c = list[which - 1]
                    b.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                        .setOverrideForType(TrackSelectionOverride(c.group.mediaTrackGroup, c.index))
                    p.trackSelectionParameters = b.build()
                    tell(null, lang(c.group.getTrackFormat(c.index)) ?: "und")
                }
            }
            .show()
    }

    private fun pickPicture() {
        val modes = PictureSize.MODES
        AlertDialog.Builder(activity)
            .setTitle("Picture size")
            .setSingleChoiceItems(modes.map { PictureSize.NAMES[it] ?: it }.toTypedArray(), modes.indexOf(activity.picture.mode)) { d, which ->
                d.dismiss()
                activity.picture.pick(modes[which])
            }
            .show()
    }

    /** The page remembers the pick for the show (it starts that way next time). */
    private fun tell(audio: String?, text: String?) {
        val o = JSONObject().put("type", "tracks").put("id", player()?.currentMediaItem?.mediaId ?: "")
        if (audio != null) o.put("audio", audio)
        if (text != null) o.put("text", text)
        activity.toPage(o)
    }
}

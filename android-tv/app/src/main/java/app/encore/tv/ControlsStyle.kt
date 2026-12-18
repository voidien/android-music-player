package app.encore.tv

import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.graphics.PathParser
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.PlayerView
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.roundToInt

/**
 * The player's controls, two ways (Account → Player controls):
 *  - "standard": Media3's own (play buttons in the middle, the bar and time at the bottom);
 *  - "big": like SmartTube's, everything near the bar at the bottom: the title and channel, a row
 *    of buttons (play, previous, next, search), the bar, then a row with quality, channel, like,
 *    Watch later, Up next and more, the time on the right and a clock above it.
 * "big" only while the video fills the screen. Media3's own views are moved about (not replaced),
 * so the bar keeps its chapters, SponsorBlock marks and preview pictures (SeekExtras); everything
 * moved is put back as it was for "standard".
 */
@UnstableApi
class ControlsStyle(private val activity: MainActivity, private val view: PlayerView) {
    /** Material 3's tonal fill on the video: a light grey that reads over a bright or a dark picture. */
    private val TONAL = 0x2EFFFFFF
    private fun dp(n: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, n.toFloat(), activity.resources.displayMetrics).roundToInt()
    private fun <T : View> find(id: Int): T? = view.findViewById(id)

    private val controller: FrameLayout? = find(androidx.media3.ui.R.id.exo_controller)
    private val center: LinearLayout? = find(androidx.media3.ui.R.id.exo_center_controls)

    // A video an hour or longer: the place in it with its hour too ("0:00:39 · 3:24:06", not "00:39 · 3:24:06"; the
    // QA report's P2). Media3 writes each time on its own; this goes over the place after it, and while seeking.
    private val positionText: TextView? = find(androidx.media3.ui.R.id.exo_position)
    private fun hourPlace(ms: Long) {
        val dur = view.player?.duration ?: return
        if (dur == androidx.media3.common.C.TIME_UNSET || dur < 3_600_000L) return
        val s = (ms.coerceAtLeast(0) + 500) / 1000
        positionText?.text = String.format(Locale.US, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60)
    }
    init {
        lookAll(controller)   // (Material 3's tonal buttons, on a TV and a phone: the owner's pick, 2026-11-07)
        (controller as? androidx.media3.ui.PlayerControlView)?.setProgressUpdateListener { position, _ -> hourPlace(position) }
        find<View>(androidx.media3.ui.R.id.exo_progress)?.let { it as? androidx.media3.ui.TimeBar }?.addListener(object : androidx.media3.ui.TimeBar.OnScrubListener {
            override fun onScrubStart(timeBar: androidx.media3.ui.TimeBar, position: Long) = hourPlace(position)
            override fun onScrubMove(timeBar: androidx.media3.ui.TimeBar, position: Long) = hourPlace(position)
            override fun onScrubStop(timeBar: androidx.media3.ui.TimeBar, position: Long, canceled: Boolean) = hourPlace(position)
        })
    }
    private val bottomBar: View? = find(androidx.media3.ui.R.id.exo_bottom_bar)
    private val time: View? = find(androidx.media3.ui.R.id.exo_time)
    private val basic: LinearLayout? = find(androidx.media3.ui.R.id.exo_basic_controls)
    private val bar: View? = find(androidx.media3.ui.R.id.exo_progress)
    private val play: View? = find(androidx.media3.ui.R.id.exo_play_pause)
    private val prev: View? = find(androidx.media3.ui.R.id.exo_prev)
    private val next: View? = find(androidx.media3.ui.R.id.exo_next)
    private val gear: View? = find(androidx.media3.ui.R.id.exo_settings)

    // how things were, to put them back
    private val saved = mutableMapOf<View, ViewGroup.LayoutParams>()
    private var centerOrder: List<View> = emptyList()
    private val barBg = bottomBar?.background
    var big = false
        private set

    // ------------------------------------------------------------ what's added
    private val title = TextView(activity).apply {
        setTextColor(Color.WHITE); textSize = 26f; maxLines = 1; ellipsize = TextUtils.TruncateAt.END
        typeface = android.graphics.Typeface.create("sans-serif-light", android.graphics.Typeface.NORMAL)
        setShadowLayer(6f, 0f, 1f, Color.BLACK)
    }
    private val sub = TextView(activity).apply {
        setTextColor(Color.parseColor("#E6FFFFFF")); textSize = 15f; maxLines = 1; ellipsize = TextUtils.TruncateAt.END
        setShadowLayer(5f, 0f, 1f, Color.BLACK)
    }
    private val info = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL
        visibility = View.GONE
        addView(title); addView(sub, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(4) })
    }
    private val clock = TextView(activity).apply {
        setTextColor(Color.parseColor("#CCFFFFFF")); textSize = 15f; visibility = View.GONE
        setShadowLayer(5f, 0f, 1f, Color.BLACK)
    }
    private var liked = false
    private var later = false
    private var hasChannel = false
    private var addon = false   // a movie or an episode (from the profile's addon), not a YouTube video
    private var metaId: String? = null
    private var wrongEp = false   // an episode (not a kids profile's): More → Wrong episode? (the page's menu: the owner, 2026-12-10)

    /** An icon button's look, Material 3's tonal icon button (the owner's pick, 2026-11-07): a soft disc always; on
     *  focus a light disc with a white ring, plain to see across the room (Media3's own was a faint grey circle: the QA
     *  report's m4); pressed, lighter. */
    private fun focusLook(): android.graphics.drawable.Drawable = android.graphics.drawable.StateListDrawable().apply {
        fun disc(fill: Int, stroke: Int) = android.graphics.drawable.GradientDrawable().apply {
            shape = android.graphics.drawable.GradientDrawable.OVAL; setColor(fill); if (stroke != 0) setStroke(dp(3), stroke)
        }
        addState(intArrayOf(android.R.attr.state_focused), disc(0x59FFFFFF, Color.WHITE))
        addState(intArrayOf(android.R.attr.state_pressed), disc(0x47FFFFFF, 0))
        addState(intArrayOf(), disc(TONAL, 0))
    }

    /** Media3's own icon buttons (play, previous, next, CC, the gear...) get the same look as ours. */
    private fun lookAll(v: View?) {
        when (v) {
            is ImageButton -> v.background = focusLook()
            is ViewGroup -> for (i in 0 until v.childCount) lookAll(v.getChildAt(i))
        }
    }

    private fun button(desc: String, path: String, what: String): ImageButton = ImageButton(activity).apply {
        contentDescription = desc
        setImageDrawable(PathIcon(path))
        scaleType = android.widget.ImageView.ScaleType.FIT_CENTER
        background = focusLook()
        setPadding(dp(12), dp(12), dp(12), dp(12))
        isFocusable = true
        visibility = View.GONE
        setOnClickListener { act(what) }
    }

    /** A button with its name written by its icon (the big controls' Audio, Subtitles and Picture size: plain
     *  icons for those didn't say what they do). */
    private fun pill(desc: String, path: String, what: String): TextView = TextView(activity).apply {
        text = desc
        contentDescription = desc
        setTextColor(Color.WHITE); textSize = 16f
        setCompoundDrawablesRelative(PathIcon(path).apply { setBounds(0, 0, dp(24), dp(24)) }, null, null, null)
        compoundDrawablePadding = dp(8)
        gravity = Gravity.CENTER_VERTICAL
        maxLines = 1
        background = android.graphics.drawable.StateListDrawable().apply {
            fun shape(fill: Int, stroke: Int) = android.graphics.drawable.GradientDrawable().apply {
                cornerRadius = dp(22).toFloat(); setColor(fill); if (stroke != 0) setStroke(dp(2), stroke)
            }
            addState(intArrayOf(android.R.attr.state_focused), shape(0x59FFFFFF, Color.WHITE))
            addState(intArrayOf(android.R.attr.state_pressed), shape(0x47FFFFFF, 0))
            addState(intArrayOf(), shape(TONAL, 0))
        }
        setPadding(dp(14), dp(8), dp(18), dp(8))
        isFocusable = true
        isClickable = true
        visibility = View.GONE
        setOnClickListener { act(what) }
    }

    // the top row, after play / previous / next
    private val repeat = button("Repeat this video", ICON_REPEAT, "repeat")
    private val shuffle = button("Shuffle Up next", ICON_SHUFFLE, "shuffle")
    private val pip = button("Picture in picture", ICON_PIP, "pip")
    private val screenOff = button("Screen off (sound keeps playing)", ICON_SCREEN_OFF, "screenoff")
    private val audioOnly = button("Sound only", ICON_AUDIO, "audioonly")
    private val search = button("Search", ICON_SEARCH, "search")
    private val chaptersB = button("Chapters", ICON_CHAPTERS, "chapters")
    private val top = listOf(chaptersB, repeat, shuffle, pip, screenOff, audioOnly, search)
    // the standard controls' own Chapters button (by the quality button)
    private val chaptersStd = button("Chapters", ICON_CHAPTERS, "chapters")
    // ... and a More button: every option the big controls have, in a list (not all on screen)
    private val moreStd = button("More options", ICON_MORE, "options")
    // the bottom row, before the captions and quality buttons
    private val channel = button("Channel", ICON_CHANNEL, "channel")
    private val like = button("Like", ICON_LIKE, "like")
    private val laterB = button("Watch later", ICON_LATER, "later")
    private val playlist = button("Save to playlist", ICON_PLAYLIST, "playlist")
    private val queue = button("Queue", ICON_QUEUE, "queue")
    private val infoB = button("About this video", ICON_INFO, "info")
    private val comments = button("Comments", ICON_COMMENTS, "comments")
    private val upNext = button("Up next", ICON_UPNEXT, "upnext")
    private val more = button("More", ICON_MORE, "more")
    // a movie or an episode: its sound tracks, subtitles and picture size (instead of YouTube's buttons)
    private val audioB = pill("Audio", ICON_SOUND, "audio")
    private val subsB = pill("Subtitles", ICON_SUBTITLES, "subs")
    private val pictureB = pill("Picture: Fit", ICON_ASPECT, "picture")
    // ... and Sound (even volume, clear dialogue, night; YouTube videos too)
    private val soundB = pill("Sound: Off", ICON_EQ, "sound")
    // ... and an episode's Wrong episode? on the controls themselves (the owner, 2026-12-11: "add the same menu and button
    // to the player for TV shows. The overlay itself"): the page's "which episode was it?" over the video
    private val wrongB = pill("Wrong episode?", ICON_WRONG, "wrongep")
    // ... and a Live TV channel's More (Record what's on now, What's on nearby, Sleep timer, Stats): the big controls
    // had no way to them, only the standard controls' More did (the box test of 0.3.0, 2026-12-18)
    private val liveMoreB = pill("More", ICON_MORE, "options")
    private val pills = listOf(audioB, soundB, subsB, pictureB, wrongB, liveMoreB)
    private val added = listOf(channel, like, laterB, playlist, queue, infoB, comments, upNext, more)
    // ... and in the standard controls, by the gear
    private val audioStd = button("Audio", ICON_SOUND, "audio")
    private val subsStd = button("Subtitles", ICON_SUBTITLES, "subs")
    private val pictureStd = button("Picture size", ICON_ASPECT, "picture")
    private val soundStd = button("Sound", ICON_EQ, "sound")
    private val wrongStd = button("Wrong episode?", ICON_WRONG, "wrongep")
    // over the (black) picture while it's sound only
    private val soundLabel = TextView(activity).apply {
        text = "Sound only"
        setTextColor(Color.parseColor("#B3FFFFFF")); textSize = 18f; gravity = Gravity.CENTER; visibility = View.GONE
    }
    // the big controls' bottom row: our buttons on the left, Media3's (captions, gear, full screen) at
    // the right with the time just before them, like other players
    private val leftRow = LinearLayout(activity).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
    private val keepTime = View.OnLayoutChangeListener { _, _, _, _, _, _, _, _, _ ->
        if (big) (time?.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
            val want = (basic?.width ?: 0) + dp(8)
            if (lp.rightMargin != want) { lp.rightMargin = want; time.layoutParams = lp }
        }
    }
    private var shuffled = false
    private var live = false
    /** A Live TV channel: More's "Record what's on now" (its words from the page: "Recording…" once it records), and
     *  "What's on nearby" (the page sends the channels: NearbyCard). The owner's n1, 2026-12-18. */
    private var record = ""
    private var nearby = false
    /** A Live TV channel playing (not a recording, not YouTube's live): Up and Down change the channel. */
    val liveChannel get() = addon && live

    private val main = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            clock.text = SimpleDateFormat("EEE MMM d  h:mm a", Locale.getDefault()).format(Date())
            main.postDelayed(this, 30_000)
        }
    }

    /** Media3's controls slide their rows out of sight (moved down, faded, the bar shrunk) as they
     *  hide, and put them back as they show, by animating. With the big controls the animation is off,
     *  and rows left moved out (by an earlier hide) would stay out of sight: while they show, put
     *  every row where it belongs, each frame (cheap: a few numbers compared). */
    private val keepRows = android.view.ViewTreeObserver.OnPreDrawListener {
        if (big && controller?.visibility == View.VISIBLE) {
            for (v in listOfNotNull(bottomBar, center, bar, basic, time)) {
                if (v.translationY != 0f) v.translationY = 0f
                if (v.translationX != 0f) v.translationX = 0f
                if (v.alpha != 1f) v.alpha = 1f
                if (v.scaleX != 1f) v.scaleX = 1f
                if (v.scaleY != 1f) v.scaleY = 1f
                if (v.visibility != View.VISIBLE) v.visibility = View.VISIBLE
            }
        }
        true
    }

    init {
        controller?.viewTreeObserver?.addOnPreDrawListener(keepRows)
        controller?.let { c ->
            c.addView(info, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.START))
            c.addView(clock, FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.END))
        }
        for (b in top) center?.addView(b)
        val size = gear?.layoutParams?.let { LinearLayout.LayoutParams(it.width, it.height) }
            ?: LinearLayout.LayoutParams(dp(48), dp(48))
        // the big controls' own buttons live in their row (in the controls only while big): kept out of
        // Media3's row even hidden, or it counts them, thinks its buttons don't fit and shows its ">"
        for (b in pills) leftRow.addView(b, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = dp(10) })
        for (b in added) leftRow.addView(b, LinearLayout.LayoutParams(size))
        basic?.addView(chaptersStd, 0, LinearLayout.LayoutParams(size))
        basic?.addView(moreStd, 1, LinearLayout.LayoutParams(size))
        basic?.addView(pictureStd, 2, LinearLayout.LayoutParams(size))
        basic?.addView(audioStd, 3, LinearLayout.LayoutParams(size))
        basic?.addView(subsStd, 4, LinearLayout.LayoutParams(size))
        basic?.addView(soundStd, 5, LinearLayout.LayoutParams(size))
        basic?.addView(wrongStd, 6, LinearLayout.LayoutParams(size))
        view.overlayFrameLayout?.addView(soundLabel, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        listOfNotNull(center, bottomBar, time, basic, bar, play, prev, next).forEach { saved[it] = copy(it.layoutParams) }
        centerOrder = center?.let { c -> (0 until c.childCount).map { c.getChildAt(it) }.filter { it !in top } } ?: emptyList()
    }

    private fun copy(lp: ViewGroup.LayoutParams): ViewGroup.LayoutParams = when (lp) {
        is FrameLayout.LayoutParams -> FrameLayout.LayoutParams(lp)
        is LinearLayout.LayoutParams -> LinearLayout.LayoutParams(lp)
        is ViewGroup.MarginLayoutParams -> ViewGroup.MarginLayoutParams(lp)
        else -> ViewGroup.LayoutParams(lp)
    }

    /** From the page: {id, title, sub, liked, later, channel}. */
    fun meta(o: JSONObject) {
        metaId = o.optString("id")
        title.text = o.optString("title")
        sub.text = o.optString("sub")
        liked = o.optBoolean("liked")
        later = o.optBoolean("later")
        hasChannel = o.optBoolean("channel")
        addon = o.optBoolean("addon")
        wrongEp = o.optBoolean("wrongep")
        shuffled = o.optBoolean("shuffle")
        live = o.optBoolean("live")
        record = o.optString("record")
        nearby = o.optBoolean("nearby")
        view.setShowSubtitleButton(!addon)   // (a movie or an episode has its own Subtitles button)
        drawButtons()
    }

    /** An episode's Wrong episode? (not a kids profile's): its menu over the video on a TV, on the page on a phone. */
    private fun canWrong() = addon && wrongEp

    /** The standard controls' More list: what the big controls show as buttons. */
    private fun options() {
        val tv = activity.isTV
        val page = activity.pageShown   // (a phone sideways: the page isn't on screen, so none of its parts)
        val looping = activity.player.controller?.repeatMode == androidx.media3.common.Player.REPEAT_MODE_ONE
        val sound = activity.player.audioOnlyChosen
        val items = if (addon) listOfNotNull(   // a movie or an episode: nothing of YouTube's
            // (a Live TV channel, the owner's n1: Record what's on now, and the channels either side with now and next)
            if (live && record.isNotEmpty()) record to "record" else null,
            if (live && nearby) "What's on nearby" to "nearby" else null,
            "Audio" to "audio",
            "Subtitles" to "subs",
            "Picture size: " + (PictureSize.NAMES[activity.pictureMode] ?: "Fit") to "picture",
            "Sound: " + Sound.name(Sound.settings.mode) to "sound",
            if (activity.canPip()) "Picture-in-picture" to "pip" else null,
            "Screen off (the sound plays on)" to "screenoff",
            activity.sleepLabel() to "sleep",
            (if (sound) "Sound only: on (picture back)" else "Sound only") to "audioonly",
            if (canWrong()) "Wrong episode?" to "wrongep" else null,
            "Stats" to "stats",
        ) else listOfNotNull(
            if (!live) "Sound: " + Sound.name(Sound.settings.mode) to "sound" else null,
            if (activity.seek.hasChapters) "Chapters" to "chapters" else null,
            if (!live) (if (looping) "Repeat: on (turn off)" else "Repeat this video") to "repeat" else null,
            if (tv || page) (if (shuffled) "Shuffle Up next: on (turn off)" else "Shuffle Up next") to "shuffle" else null,
            if (activity.canPip()) "Picture-in-picture" to "pip" else null,
            "Screen off (the sound plays on)" to "screenoff",
            activity.sleepLabel() to "sleep",
            if (!live) (if (sound) "Sound only: on (picture back)" else "Sound only") to "audioonly" else null,
            if (hasChannel && (tv || page)) "Go to the channel" to "channel" else null,
            (if (liked) "Liked (unlike)" else "Like") to "like",
            (if (later) "In Watch later (remove)" else "Save to Watch later") to "later",
            if (tv || page) "Save to playlist" to "playlist" else null,
            if (tv || page) "Queue" to "queue" else null,
            if (tv || page) "About this video" to "info" else null,
            if (tv || page) "Comments" to "comments" else null,
            if (tv) "Up next" to "upnext" else null,
            if (tv || page) "Search" to "search" else null,
            "Stats" to "stats",
        )
        MaterialAlertDialogBuilder(activity)
            .setTitle(title.text.toString().ifBlank { "This video" })
            .setItems(items.map { it.first }.toTypedArray()) { d, i -> d.dismiss(); act(items[i].second) }
            .show()
    }

    fun drawButtons() {
        chaptersStd.visibility = if (!big && activity.seek.hasChapters) View.VISIBLE else View.GONE
        moreStd.visibility = if (!big && metaId != null) View.VISIBLE else View.GONE
        val sizeName = PictureSize.NAMES[activity.pictureMode] ?: "Fit"
        for (b in listOf(pictureStd, audioStd, subsStd)) b.visibility = if (!big && addon) View.VISIBLE else View.GONE
        pictureStd.contentDescription = "Picture size: $sizeName"
        pictureB.text = "Picture: $sizeName"
        pictureB.contentDescription = "Picture size: $sizeName"
        soundB.text = "Sound: ${Sound.short()}"
        soundB.contentDescription = "Sound: ${Sound.name(Sound.settings.mode)}"
        soundStd.contentDescription = soundB.contentDescription
        soundStd.visibility = if (!big && activity.isTV && !live && metaId != null) View.VISIBLE else View.GONE   // (phones: in More)
        wrongStd.visibility = if (!big && canWrong()) View.VISIBLE else View.GONE
        if (!big) return
        val accent = Color.parseColor("#FF4E5B")
        fun lit(b: ImageButton, on: Boolean) { (b.drawable as? PathIcon)?.color = if (on) accent else Color.WHITE; b.isActivated = on; b.invalidate() }
        val looping = activity.player.controller?.repeatMode == androidx.media3.common.Player.REPEAT_MODE_ONE
        lit(like, liked); lit(laterB, later); lit(repeat, looping); lit(shuffle, shuffled); lit(audioOnly, activity.player.audioOnlyChosen)
        (repeat.drawable as? PathIcon)?.setPath(if (looping) ICON_REPEAT_ONE else ICON_REPEAT)
        like.contentDescription = if (liked) "Liked" else "Like"
        laterB.contentDescription = if (later) "In Watch later" else "Watch later"
        repeat.contentDescription = if (looping) "Repeat: on" else "Repeat this video"
        shuffle.contentDescription = if (shuffled) "Shuffle: on" else "Shuffle Up next"
        audioOnly.contentDescription = if (activity.player.audioOnlyChosen) "Sound only: on" else "Sound only"
        val tv = activity.isTV
        fun show(b: View, on: Boolean) { b.visibility = if (on) View.VISIBLE else View.GONE }
        for (b in pills) show(b, when {
            b === soundB -> !live
            b === wrongB -> canWrong()
            b === liveMoreB -> addon && live && (record.isNotEmpty() || nearby)
            else -> addon
        })
        show(channel, hasChannel && !addon)
        show(like, !addon); show(laterB, !addon)
        // the panel over the video (Up next, queue, info, comments, menus) is on TV boxes
        for (b in listOf(playlist, queue, infoB, comments, upNext, more, search, shuffle)) show(b, tv && !addon)
        show(repeat, !live && !addon)
        show(pip, activity.canPip())
        show(screenOff, true)
        show(chaptersB, activity.seek.hasChapters && !addon)
        show(audioOnly, !live)
    }

    private fun act(what: String) {
        val page = { activity.toPage(JSONObject().put("type", "command").put("name", "action").put("what", what)) }
        when (what) {
            "options" -> options()
            "stats" -> activity.quality.stats()
            "tracks" -> gear?.performClick()   // (the gear opens Audio & subtitles for a movie or an episode)
            "audio" -> activity.quality.tracks.openAudio()
            "subs" -> activity.quality.tracks.openSubtitles()
            "picture" -> activity.quality.tracks.openPicture()
            "sound" -> activity.soundMenu.open()
            "upnext" -> activity.openOverlay()
            // the panel over the video on TV boxes; on a phone the page (below the video) shows them
            "more", "playlist", "queue", "info", "comments" -> { if (activity.isTV) activity.openOverlay(); page() }
            "wrongep" -> activity.openWrongEpisode()
            "repeat" -> activity.player.controller?.let { c ->
                c.repeatMode = if (c.repeatMode == androidx.media3.common.Player.REPEAT_MODE_ONE) androidx.media3.common.Player.REPEAT_MODE_OFF
                else androidx.media3.common.Player.REPEAT_MODE_ONE
                drawButtons()
                android.widget.Toast.makeText(activity, if (c.repeatMode == androidx.media3.common.Player.REPEAT_MODE_ONE) "Repeating this video" else "Repeat off", android.widget.Toast.LENGTH_SHORT).show()
            }
            "pip" -> activity.enterPip()
            "chapters" -> activity.seek.openChapters()
            "screenoff" -> activity.screenOff(true)
            "sleep" -> activity.sleepMenu()
            "audioonly" -> {
                activity.player.chooseAudioOnly(!activity.player.audioOnlyChosen)
                soundLabel.visibility = if (activity.player.audioOnlyChosen) View.VISIBLE else View.GONE
                drawButtons()
                android.widget.Toast.makeText(activity, if (activity.player.audioOnlyChosen) "Sound only (the picture isn't downloaded)" else "Picture back on", android.widget.Toast.LENGTH_SHORT).show()
            }
            "shuffle" -> { shuffled = !shuffled; drawButtons(); page() }
            "nearby" -> { activity.nearby.browse = true; page() }   // (the card from More: the arrows move along it)
            else -> {
                if (what == "like") liked = !liked
                if (what == "later") later = !later
                if (what == "like" || what == "later") drawButtons()
                activity.toPage(JSONObject().put("type", "command").put("name", "action").put("what", what))
            }
        }
    }

    // ---- the remote, big controls: top row ↓ the bar ↓ the bottom row (↓ again: Up next), and back up.
    // Worked out here: a plain focus search from the top row can miss the bar and the row below it.
    private fun inside(v: View?, parent: View?): Boolean {
        var p: View? = v
        while (p != null && parent != null) { if (p === parent) return true; p = p.parent as? View }
        return false
    }
    private val barOk get() = bar?.takeIf { it.isShown && it.isFocusable }

    // the column you were in (the middle of the button you left a row from, on screen), so going
    // through the bar lands on the button above or below it, not the row's first
    private var column = -1

    private fun midX(v: View): Int { val at = IntArray(2); v.getLocationOnScreen(at); return at[0] + v.width / 2 }

    private fun nearestIn(row: ViewGroup?, x: Int): View? = row?.let { r ->
        val buttons = (0 until r.childCount).map { r.getChildAt(it) }.filter { it.visibility == View.VISIBLE && it.isFocusable && it.isEnabled }
        if (x < 0) buttons.firstOrNull() else buttons.minByOrNull { kotlin.math.abs(midX(it) - x) }
    }

    private fun nearestBottom(x: Int): View? {
        val a = nearestIn(leftRow.takeIf { it.parent != null }, x)
        val b = nearestIn(basic, x)
        if (a == null || b == null || x < 0) return a ?: b
        return if (kotlin.math.abs(midX(a) - x) <= kotlin.math.abs(midX(b) - x)) a else b
    }

    /** Where ↓ goes from [f] (null: off the bottom, Up next). Only for the big controls. */
    fun below(f: View?): View? = when {
        inside(f, center) -> { column = midX(f!!); barOk ?: nearestBottom(column) }
        f === bar -> nearestBottom(column)
        else -> null
    }

    /** The row of buttons under the bar (where Up from the page's panel lands), in the column you left it from. */
    fun bottomRow(): View? = nearestBottom(column)

    /** Where ↑ goes from [f] (null: leave it to the usual search). */
    fun above(f: View?): View? = when {
        inside(f, bottomBar) -> { column = midX(f!!); barOk ?: nearestIn(center, column) }
        f === bar -> nearestIn(center, column) ?: play
        else -> null
    }

    /** Switch between the two (MainActivity: on every layout change and when the setting changes). */
    fun apply(on: Boolean) {
        if (controller == null || center == null || bottomBar == null || bar == null) return
        if (on == big) return
        big = on
        view.setControllerAnimationEnabled(!on)   // (its slide-in/out moves the rows about)
        view.setShowRewindButton(!on)
        view.setShowFastForwardButton(!on)
        if (on) {
            // a phone (sideways) has about 330 dp of height: rows closer together than on a TV
            val tight = !activity.isTV
            val side = if (activity.isTV) dp(48) else dp(28)
            val bb = if (tight) dp(48) else dp(56)
            val below = if (tight) dp(4) else dp(14)
            (bottomBar.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
                lp.height = bb; lp.bottomMargin = below; lp.leftMargin = side - dp(12); lp.rightMargin = side; bottomBar.layoutParams = lp
            }
            bottomBar.background = null
            (time?.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.gravity = Gravity.END or Gravity.CENTER_VERTICAL; time.layoutParams = lp }
            (basic?.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.gravity = Gravity.END or Gravity.CENTER_VERTICAL; basic.layoutParams = lp }
            // our buttons move to a row of their own at the left
            (bottomBar as? FrameLayout)?.let { bb ->
                if (leftRow.parent == null) bb.addView(leftRow, FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT, Gravity.START or Gravity.CENTER_VERTICAL))
            }
            basic?.addOnLayoutChangeListener(keepTime)
            val barAt = below + bb - (if (tight) dp(8) else 0)
            (bar.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
                lp.gravity = Gravity.BOTTOM; lp.bottomMargin = barAt; lp.leftMargin = side - dp(10); lp.rightMargin = side - dp(10); bar.layoutParams = lp
            }
            val rowAt = barAt + (if (tight) dp(18) else dp(38))
            (center.layoutParams as? FrameLayout.LayoutParams)?.let { lp ->
                lp.gravity = Gravity.BOTTOM or Gravity.START; lp.bottomMargin = rowAt; lp.leftMargin = side - dp(12); center.layoutParams = lp
            }
            // play first, then previous and next (then search), each the size of the bottom row's
            center.removeAllViews()
            for (v in listOfNotNull(play, prev, next) + top + centerOrder.filter { it !== play && it !== prev && it !== next }) center.addView(v)
            for (v in listOfNotNull(play, prev, next)) {
                v.layoutParams = LinearLayout.LayoutParams(dp(52), dp(52)).apply { rightMargin = dp(6) }
                v.setPadding(dp(10), dp(10), dp(10), dp(10))
            }
            for (b in top) b.layoutParams = LinearLayout.LayoutParams(dp(52), dp(52)).apply { rightMargin = dp(6) }
            (info.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.bottomMargin = rowAt + (if (tight) dp(64) else dp(84)); lp.leftMargin = side; lp.rightMargin = side; info.layoutParams = lp }
            (clock.layoutParams as? FrameLayout.LayoutParams)?.let { lp -> lp.bottomMargin = rowAt + (if (tight) dp(16) else dp(18)); lp.rightMargin = side; clock.layoutParams = lp }
            info.visibility = View.VISIBLE
            clock.visibility = View.VISIBLE
            drawButtons()
            main.removeCallbacks(tick); main.post(tick)
        } else {
            basic?.removeOnLayoutChangeListener(keepTime)
            (leftRow.parent as? ViewGroup)?.removeView(leftRow)
            for ((v, lp) in saved) v.layoutParams = copy(lp)
            bottomBar.background = barBg
            center.removeAllViews()
            for (v in centerOrder) center.addView(v)
            for (b in top) center.addView(b)
            for (v in listOfNotNull(play, prev, next)) v.setPadding(0, 0, 0, 0)
            info.visibility = View.GONE
            clock.visibility = View.GONE
            for (b in top + added) b.visibility = View.GONE
            drawButtons()   // (the standard controls' Chapters button)
            main.removeCallbacks(tick)
        }
        activity.applyDim()
        view.requestLayout()
    }

    /** The darkening under the controls: all over (standard), or rising from the bottom (big). */
    fun dimDrawable(alpha: Int): Drawable =
        if (big) GradientDrawable(GradientDrawable.Orientation.BOTTOM_TOP, intArrayOf(Color.argb(alpha, 0, 0, 0), Color.argb(alpha * 2 / 3, 0, 0, 0), Color.TRANSPARENT))
        else android.graphics.drawable.ColorDrawable(Color.argb(alpha, 0, 0, 0))

    /** A 24×24 icon from SVG path data, filled. */
    private class PathIcon(data: String) : Drawable() {
        private var path: Path = PathParser.createPathFromPathData(data)
        fun setPath(d: String) { path = PathParser.createPathFromPathData(d); invalidateSelf() }
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL; color = Color.WHITE }
        var color: Int
            get() = paint.color
            set(v) { paint.color = v; invalidateSelf() }
        override fun draw(canvas: Canvas) {
            val b = bounds
            val s = minOf(b.width(), b.height()) / 24f
            val m = Matrix().apply { setScale(s, s); postTranslate(b.left + (b.width() - 24 * s) / 2, b.top + (b.height() - 24 * s) / 2) }
            val p = Path(path).apply { transform(m) }
            canvas.drawPath(p, paint)
        }
        override fun setAlpha(alpha: Int) { paint.alpha = alpha }
        override fun setColorFilter(colorFilter: ColorFilter?) { paint.colorFilter = colorFilter }
        @Deprecated("Deprecated in Java")
        override fun getOpacity() = PixelFormat.TRANSLUCENT
        override fun getIntrinsicWidth() = 72
        override fun getIntrinsicHeight() = 72
    }

    companion object {
        // Material icons (Apache 2.0), 24×24
        const val ICON_LIKE = "M1 21h4V9H1v12zm22-11c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59C7.22 7.95 7 8.45 7 9v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z"
        const val ICON_CHANNEL = "M3 5v14a2 2 0 0 0 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2H5a2 2 0 0 0-2 2zm12 4c0 1.66-1.34 3-3 3s-3-1.34-3-3 1.34-3 3-3 3 1.34 3 3zm-9 8c0-2 4-3.1 6-3.1s6 1.1 6 3.1v1H6v-1z"
        const val ICON_LATER = "M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10 10-4.5 10-10S17.5 2 12 2zm4.2 14.2L11 13V7h1.5v5.2l4.5 2.7-.8 1.3z"
        const val ICON_UPNEXT = "M4 10h12v2H4zm0-4h12v2H4zm0 8h8v2H4zm10 0v6l5-3z"
        const val ICON_MORE = "M12 8c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zm0 2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm0 6c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2z"
        const val ICON_REPEAT = "M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4z"
        const val ICON_REPEAT_ONE = "M7 7h10v3l4-4-4-4v3H5v6h2V7zm10 10H7v-3l-4 4 4 4v-3h12v-6h-2v4zm-4-2V9h-1l-2 1v1h1.5v4H13z"
        const val ICON_SHUFFLE = "M10.59 9.17L5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41l-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z"
        const val ICON_PIP = "M19 11h-8v6h8v-6zm4 8V4.98C23 3.88 22.1 3 21 3H3c-1.1 0-2 .88-2 1.98V19c0 1.1.9 2 2 2h18c1.1 0 2-.9 2-2zm-2 .02H3V4.97h18v14.05z"
        const val ICON_SCREEN_OFF = "M1.41 1.69L0 3.1l1 1V16c0 1.1.9 2 2 2h7v2H8v2h8v-2h-2v-2h.9l6 6 1.41-1.41L1.41 1.69zM3 16V6.1L12.9 16H3zM21 2H4.83l2 2H21v12h-.17l2 2H23V4c0-1.1-.9-2-2-2z"
        const val ICON_AUDIO = "M12 3a9 9 0 0 0-9 9v7c0 1.1.9 2 2 2h4v-8H5v-1a7 7 0 0 1 14 0v1h-4v8h4c1.1 0 2-.9 2-2v-7a9 9 0 0 0-9-9z"
        const val ICON_PLAYLIST = "M14 10H2v2h12v-2zm0-4H2v2h12V6zm4 8v-4h-2v4h-4v2h4v4h2v-4h4v-2h-4zM2 16h8v-2H2v2z"
        const val ICON_QUEUE = "M4 6H2v14c0 1.1.9 2 2 2h14v-2H4V6zm16-4H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-8 12.5v-9l6 4.5-6 4.5z"
        const val ICON_INFO = "M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z"
        const val ICON_COMMENTS = "M20 2H4c-1.1 0-1.99.9-1.99 2L2 22l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zM6 9h12v2H6V9zm8 5H6v-2h8v2zm4-6H6V6h12v2z"
        const val ICON_CHAPTERS = "M3 13h2v-2H3v2zm0 4h2v-2H3v2zm0-8h2V7H3v2zm4 4h14v-2H7v2zm0 4h14v-2H7v2zM7 7v2h14V7H7z"
        const val ICON_WRONG = "M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"
        const val ICON_EQ = "M7 18h2V6H7v12zm4 4h2V2h-2v20zm-8-8h2v-4H3v4zm12 4h2V6h-2v12zm4-8v4h2v-4h-2z"
        const val ICON_SOUND = "M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"
        const val ICON_SUBTITLES = "M20 4H4c-1.11 0-2 .9-2 2v12c0 1.1.89 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zM4 12h4v2H4v-2zm10 6H4v-2h10v2zm6 0h-4v-2h4v2zm0-4H10v-2h10v2z"
        const val ICON_ASPECT = "M19 12h-2v3h-3v2h5v-5zM7 9h3V7H5v5h2V9zm14-6H3c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h18c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 16.01H3V4.99h18v14.02z"
        const val ICON_SEARCH = "M15.5 14h-.79l-.28-.27A6.47 6.47 0 0 0 16 9.5 6.5 6.5 0 1 0 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"
    }
}

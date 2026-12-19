package app.encore.tv

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.util.Calendar
import java.util.concurrent.TimeUnit

/**
 * Get it ready on a phone as it happens (the owner, 2026-12-19: "Can we show this status on my phone even when asked to
 * get ready from my TV?"): each version the profile asked Real-Debrid for, wherever it was asked, shows here while it's
 * on its way: on Android 16 and later as a Live Update (its progress on the lock screen and as a chip in the status
 * bar), before that as an ordinary notification with a progress bar. When it's done: "Ready to play" (tap: its page),
 * or that it failed; when Encore stops looking before it's done, that it's still on its way.
 *
 * What wakes it: a nudge from the server through the phone's ntfy app (PushNudges: UnifiedPush, nothing in it but
 * "something changed"), the app going to the background (a version just asked for here), and while any is on its way a
 * look again every 15 minutes (a phone without ntfy still sees it move, slowly). Each time it asks the server
 * (GET /api/tv/debrid, with the app's sign-in) what to show: nothing about the torrent comes through ntfy.
 * Phones only, with alerts on (Account → Alerts on this phone).
 */
object ReadyNotes {
    private const val CHANNEL = "ready"
    private const val DONE_CHANNEL = "alerts"   // (Alerts' own: "Ready" is told like the bell's alerts)
    private const val WORK = "encore-ready"
    private const val AGAIN = "encore-ready-again"
    private const val FRESH = 30 * 60   // a version found done within this long (seconds) is told even if never seen on its way

    fun wanted(c: Context) = !Alerts.isTV(c) && Prefs.alerts(c)

    /** Look soon ([delaySec] from now). A nudge: at once, ahead of other work where Android allows. */
    fun look(c: Context, delaySec: Long = 0) {
        if (!wanted(c)) return
        val b = OneTimeWorkRequestBuilder<ReadyWorker>()
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
        if (delaySec > 0) b.setInitialDelay(delaySec, TimeUnit.SECONDS)
        else b.setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
        WorkManager.getInstance(c.applicationContext).enqueueUniqueWork(WORK, ExistingWorkPolicy.REPLACE, b.build())
    }

    private fun lookAgain(c: Context) {
        val req = OneTimeWorkRequestBuilder<ReadyWorker>()
            .setInitialDelay(15, TimeUnit.MINUTES)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(c.applicationContext).enqueueUniqueWork(AGAIN, ExistingWorkPolicy.REPLACE, req)
    }

    /** One look (on WorkManager's thread). */
    fun check(c: Context) {
        if (!wanted(c)) return
        val server = Prefs.server(c)?.trimEnd('/') ?: return
        val o = Http.getJson(c, "/api/tv/debrid")
        val now = o.optDouble("now", System.currentTimeMillis() / 1000.0)
        val jobs = o.optJSONArray("jobs")?.let { a -> (0 until a.length()).map { a.getJSONObject(it) } } ?: emptyList()
        val nm = NotificationManagerCompat.from(c)
        val showing = Prefs.readyShowing(c).toMutableSet()
        val told = Prefs.readyTold(c).toMutableSet()
        val allowed = nm.areNotificationsEnabled()
        if (allowed) channels(c)
        var active = false
        for (j in jobs) {
            val h = j.optString("hash")
            if (h.isEmpty()) continue
            val going = j.optBoolean("checking") && !j.optBoolean("ready") && !j.optBoolean("failed")
            when {
                going -> {
                    active = true
                    showing += h
                    if (allowed) notify(nm, id(h), onTheWay(c, server, j))
                }
                j.optBoolean("ready") && h !in told && (h in showing || now - j.optDouble("done", 0.0) < FRESH) -> {
                    showing -= h
                    told += h
                    if (allowed) notify(nm, id(h), done(c, server, j, "Ready to play", "Tap to open it", DONE_CHANNEL))
                }
                h in showing -> {   // (it stopped being on its way: failed, or Encore has stopped looking)
                    showing -= h
                    if (!allowed) continue
                    if (j.optBoolean("failed")) notify(nm, id(h), done(c, server, j, "Real-Debrid couldn't get it", "Try another version", CHANNEL))
                    else notify(nm, id(h), done(c, server, j, "Still on its way", "${j.optInt("progress")}%: Encore has stopped looking; open it to look again", CHANNEL))
                }
            }
        }
        val listed = jobs.map { it.optString("hash") }.toSet()
        for (h in showing.filter { it !in listed }) { nm.cancel(id(h)); showing -= h }   // (taken off meanwhile)
        Prefs.setReadyShowing(c, showing)
        Prefs.setReadyTold(c, told.toList().takeLast(50).toSet())
        if (active) lookAgain(c)
    }

    /** Was this hash told here as ready (the bell's alert for it isn't told again)? */
    fun toldReady(c: Context, h: String) = h in Prefs.readyTold(c)

    private fun id(h: String) = ("rd:$h").hashCode()

    private fun notify(nm: NotificationManagerCompat, id: Int, n: Notification) {
        try { nm.notify(id, n) } catch (e: SecurityException) { /* (notifications switched off meanwhile) */ }
    }

    private fun channels(c: Context) {
        val m = c.getSystemService(NotificationManager::class.java)
        if (m.getNotificationChannel(CHANNEL) == null) {
            m.createNotificationChannel(NotificationChannel(CHANNEL, "Getting ready", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Versions on their way to Real-Debrid (Get it ready), as they come"
                setSound(null, null)
                enableVibration(false)
            })
        }
        if (m.getNotificationChannel(DONE_CHANNEL) == null) {
            m.createNotificationChannel(NotificationChannel(DONE_CHANNEL, "New episodes and videos", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Shows you follow, anime you're watching, and channels you put a bell on"
            })
        }
    }

    private fun open(c: Context, server: String, j: JSONObject): PendingIntent {
        val link = j.optString("link").ifEmpty { "#/debrid" }
        val i = Intent(Intent.ACTION_VIEW, Uri.parse("$server/$link"), c, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return PendingIntent.getActivity(c, id(j.optString("hash")), i, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }

    /** What it says while it's on its way: how far, how fast, time left; waiting for room; nobody sharing it. */
    private fun words(j: JSONObject): String {
        if (j.optBoolean("waiting")) return "Waiting for room on your Real-Debrid account"
        if (j.optBoolean("dead")) return "Nobody is sharing it yet: another version may be quicker"
        val bits = mutableListOf("${j.optInt("progress")}%")
        val speed = j.optLong("speed")
        if (speed > 0) bits += "%.1f MB/s".format(speed / 1_000_000.0)
        if (!j.isNull("left")) {
            val left = j.optLong("left")
            bits += if (left >= 3600) "${left / 3600} h ${left % 3600 / 60} min left" else if (left >= 60) "${left / 60} min left" else "under a minute left"
        }
        return bits.joinToString(" · ")
    }

    private fun onTheWay(c: Context, server: String, j: JSONObject): Notification {
        val p = j.optInt("progress").coerceIn(0, 100)
        val waiting = j.optBoolean("waiting")
        val title = j.optString("title").ifEmpty { "A version" }
        if (Build.VERSION.SDK_INT >= 36) {   // a Live Update (Android 16)
            val b = Notification.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_notification)
                .setColor(c.getColor(R.color.accent))
                .setContentTitle(title)
                .setContentText(words(j))
                .setContentIntent(open(c, server, j))
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setCategory(Notification.CATEGORY_PROGRESS)
                .setShortCriticalText(if (waiting) "Waiting" else "$p%")
                .setStyle(Notification.ProgressStyle()
                    .setProgressSegments(listOf(Notification.ProgressStyle.Segment(100).setColor(c.getColor(R.color.accent))))
                    .setProgress(p)
                    .setProgressIndeterminate(waiting))
            b.extras.putBoolean("android.requestPromotedOngoing", true)   // (Notification.EXTRA_REQUEST_PROMOTED_ONGOING)
            return b.build()
        }
        return NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))
            .setContentTitle(title)
            .setContentText(words(j))
            .setContentIntent(open(c, server, j))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .setCategory(NotificationCompat.CATEGORY_PROGRESS)
            .setProgress(100, p, waiting)
            .build()
    }

    private fun done(c: Context, server: String, j: JSONObject, head: String, sub: String, channel: String): Notification {
        val quiet = Alerts.quiet(Calendar.getInstance().get(Calendar.HOUR_OF_DAY))
        return NotificationCompat.Builder(c, channel)
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))
            .setContentTitle(head)
            .setContentText(j.optString("title"))
            .setStyle(NotificationCompat.BigTextStyle().bigText(j.optString("title") + "\n" + sub))
            .setContentIntent(open(c, server, j))
            .setAutoCancel(true)
            .setSilent(quiet || channel == CHANNEL)   // (at night, and for the quiet endings: no sound)
            .setCategory(NotificationCompat.CATEGORY_STATUS)
            .build()
    }

    /** Before Android 12 an urgent look runs as a short foreground job, with this to show meanwhile. */
    fun working(c: Context): ForegroundInfo {
        channels(c)
        val n = NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Looking at Get it ready")
            .setSilent(true)
            .build()
        return ForegroundInfo(WORK.hashCode(), n)
    }
}

/** One [ReadyNotes.check]: a failure (offline, signed out) waits for the next nudge or look. */
class ReadyWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        try { ReadyNotes.check(applicationContext) } catch (e: Exception) { /* the next one */ }
        return Result.success()
    }

    override fun getForegroundInfo(): ForegroundInfo = ReadyNotes.working(applicationContext)
}

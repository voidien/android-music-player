package app.encore.tv

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.UiModeManager
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.util.Calendar
import java.util.concurrent.TimeUnit

/**
 * Alerts on phones (the server's alerts.py): new episodes of shows the profile follows, episodes out for anime it's
 * Watching, and new videos from channels with a bell. Checked about once an hour (WorkManager), never between 22:00 and
 * 08:00: what came at night is told at the first check after 8. A tap opens it in Encore TV. TV boxes don't check.
 *
 * Only what came after the last one notified here ("at", the server's clock); the first check on a phone notifies
 * nothing (no burst for the past week).
 *
 * Live TV programmes the profile asked to be reminded of (the Guide's Remind me) are told at their start, at night too:
 * the server says when the next one starts ("remind_next") and a one-time check is booked for then; the page asks for a
 * check at once when one is set ([lookAt] 0), so even one starting within the hour is told. Each is told once (its key).
 */
object Alerts {
    private const val WORK = "encore-alerts"
    private const val CHANNEL = "alerts"
    private const val GROUP = "app.encore.tv.alerts"
    private const val MAX_EACH = 6
    private const val REMIND = "encore-remind"

    fun isTV(c: Context): Boolean =
        (c.getSystemService(Context.UI_MODE_SERVICE) as UiModeManager).currentModeType == Configuration.UI_MODE_TYPE_TELEVISION

    /** Quiet hours: 22:00 to 08:00 on the phone's clock. */
    fun quiet(hour: Int) = hour >= 22 || hour < 8

    /** On (at start, and when switched on in Account): checks about hourly from now on. Off, or a TV box: none. */
    fun schedule(c: Context) {
        val wm = WorkManager.getInstance(c.applicationContext)
        if (isTV(c) || !Prefs.alerts(c)) { wm.cancelUniqueWork(WORK); return }
        val req = PeriodicWorkRequestBuilder<AlertsWorker>(1, TimeUnit.HOURS)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        wm.enqueueUniquePeriodicWork(WORK, ExistingPeriodicWorkPolicy.KEEP, req)
    }

    /** A one-time check [delaySec] from now: the next reminded programme's start (0: now, one was just set). */
    fun lookAt(c: Context, delaySec: Long) {
        if (isTV(c) || !Prefs.alerts(c)) return
        val req = OneTimeWorkRequestBuilder<AlertsWorker>()
            .setInitialDelay(delaySec.coerceAtLeast(0), TimeUnit.SECONDS)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        WorkManager.getInstance(c.applicationContext).enqueueUniqueWork(REMIND, ExistingWorkPolicy.REPLACE, req)
    }

    /** One check (on WorkManager's thread). Returns how many it told. */
    fun check(c: Context): Int {
        if (isTV(c) || !Prefs.alerts(c)) return 0
        val server = Prefs.server(c)?.trimEnd('/') ?: return 0
        val o = Http.getJson(c, "/api/tv/alerts")
        val now = o.optDouble("now", 0.0)
        val next = o.optDouble("remind_next", 0.0)
        if (now > 0 && next > now) lookAt(c, (next - now).toLong() + 15)   // (the next reminded programme: a look just after it starts)
        val all = o.optJSONArray("items")?.let { items -> (0 until items.length()).map { items.getJSONObject(it) } } ?: return 0
        val nm = NotificationManagerCompat.from(c)
        val reminded = programmes(c, nm, server, all, now)
        if (quiet(Calendar.getInstance().get(Calendar.HOUR_OF_DAY))) return reminded
        val since = Prefs.alertsSince(c)
        if (since <= 0.0) { Prefs.setAlertsSince(c, now); return reminded }   // (the first check here: from now on)
        val fresh = all.filter { it.optDouble("at", 0.0) > since && it.optString("kind") != "kidask" && it.optString("kind") != "programme" &&
            !(it.optString("kind") == "debrid" && ReadyNotes.toldReady(c, it.optString("key").removePrefix("debrid:"))) }   // (a kid's ask: KidAsks, sooner; a version ReadyNotes told as ready)
        if (fresh.isEmpty()) return reminded
        Prefs.setAlertsSince(c, fresh.maxOf { it.optDouble("at", 0.0) })
        if (!nm.areNotificationsEnabled()) return reminded
        channel(c)
        val shown = fresh.take(MAX_EACH)
        for (a in shown) post(c, nm, server, a, fresh.size > 1)
        if (fresh.size > 1) summary(c, nm, server, fresh)
        return reminded + shown.size
    }

    /** Reminded Live TV programmes on now and not told here yet: told at any hour (they were asked for), once each. */
    private fun programmes(c: Context, nm: NotificationManagerCompat, server: String, all: List<JSONObject>, now: Double): Int {
        val told = Prefs.remindTold(c).toMutableSet()
        val due = all.filter {
            it.optString("kind") == "programme" && it.optString("key") !in told && (it.optJSONObject("item")?.optDouble("stop", 0.0) ?: 0.0) > now
        }
        if (due.isEmpty()) return 0
        told += due.map { it.optString("key") }
        Prefs.setRemindTold(c, told.sortedBy { it.substringAfterLast(':').toLongOrNull() ?: 0L }.takeLast(50).toSet())   // (keys end in the start)
        if (!nm.areNotificationsEnabled()) return 0
        channel(c)
        for (a in due) post(c, nm, server, a, false)
        return due.size
    }

    private fun channel(c: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        val m = c.getSystemService(NotificationManager::class.java)
        if (m.getNotificationChannel(CHANNEL) == null) {
            m.createNotificationChannel(NotificationChannel(CHANNEL, "New episodes and videos", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Shows you follow, anime you're watching, and channels you put a bell on"
            })
        }
    }

    /** Opens [link] (the page's own address, "#/play/…") in the app. */
    private fun open(c: Context, server: String, link: String, code: Int): PendingIntent {
        val i = Intent(Intent.ACTION_VIEW, Uri.parse("$server/$link"), c, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return PendingIntent.getActivity(c, code, i, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
    }

    private fun title(a: JSONObject) = when (a.optString("kind")) {
        "episode" -> "New episode: " + a.optString("title")
        "programme" -> "On now: " + a.optString("title")
        else -> a.optString("title")
    }

    private fun post(c: Context, nm: NotificationManagerCompat, server: String, a: JSONObject, grouped: Boolean) {
        val key = a.optString("key")
        val b = NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))   // (Encore's red on the icon and actions, where Android shows it)
            .setContentTitle(title(a))
            .setContentText(a.optString("sub"))
            .setStyle(NotificationCompat.BigTextStyle().bigText(a.optString("sub")))
            .setContentIntent(open(c, server, a.optString("link"), key.hashCode()))
            .setAutoCancel(true)
            .setCategory(NotificationCompat.CATEGORY_RECOMMENDATION)
        if (grouped) b.setGroup(GROUP)
        picture(c, a.optString("thumb"))?.let { b.setLargeIcon(it) }
        try { nm.notify(key.hashCode(), b.build()) } catch (e: SecurityException) { /* (notifications switched off meanwhile) */ }
    }

    private fun summary(c: Context, nm: NotificationManagerCompat, server: String, all: List<JSONObject>) {
        val style = NotificationCompat.InboxStyle().setSummaryText("${all.size} new")
        for (a in all.take(6)) style.addLine(title(a) + " · " + a.optString("sub"))
        val b = NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setColor(c.getColor(R.color.accent))   // (Encore's red on the icon and actions, where Android shows it)
            .setContentTitle("${all.size} new for you")
            .setContentText(all.joinToString(", ") { it.optString("title") }.take(200))
            .setStyle(style)
            .setGroup(GROUP)
            .setGroupSummary(true)
            .setContentIntent(open(c, server, "#/alerts", GROUP.hashCode()))
            .setAutoCancel(true)
        try { nm.notify(GROUP.hashCode(), b.build()) } catch (e: SecurityException) { }
    }

    /** The picture, through the server's own picture proxy (with the sign-in), small; the server's own (a channel's logo) as it is. */
    private fun picture(c: Context, url: String) = if (url.isEmpty()) null else runCatching {
        val bytes = Http.getBytes(c, if (url.startsWith("/api/")) url else "/api/img?u=" + Uri.encode(url) + "&s=320", 1_000_000)
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
    }.getOrNull()
}

/** WorkManager's hourly turn: one [Alerts.check]. A failure (offline, signed out) waits for the next hour. */
class AlertsWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        try { Alerts.check(applicationContext) } catch (e: Exception) { /* next hour */ }
        try { PushNudges.hand(applicationContext) } catch (e: Exception) { /* (the push address, for the profile signed in now) */ }
        return Result.success()
    }
}

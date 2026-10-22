package app.encore.tv

import android.content.Context
import android.net.ConnectivityManager
import java.net.Inet4Address
import java.util.Collections
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Finds Encore TV on the home network: asks every address next to this device's (its /24) on
 *  Encore TV's home port, quickly and a few dozen at a time. A TV box has no keyboard to type an
 *  address with, so the setup screen offers what this finds as buttons. */
object Lan {
    const val PORT = 8082

    /** This device's home-network address (192.168.1.23), or null (no Wi-Fi or Ethernet). */
    fun ownAddress(ctx: Context): String? {
        val cm = ctx.getSystemService(ConnectivityManager::class.java) ?: return null
        val lp = cm.getLinkProperties(cm.activeNetwork) ?: return null
        return lp.linkAddresses.map { it.address }
            .firstOrNull { it is Inet4Address && it.isSiteLocalAddress }?.hostAddress
    }

    /** The servers found ("http://192.168.1.10:8082"), lowest address first; takes a few seconds. */
    fun scan(ctx: Context): List<String> {
        val own = ownAddress(ctx) ?: return emptyList()
        val prefix = own.substringBeforeLast('.')
        val found = Collections.synchronizedList(mutableListOf<Pair<Int, String>>())
        val pool = Executors.newFixedThreadPool(48)
        for (n in 1..254) {
            pool.execute {
                val url = "http://$prefix.$n:$PORT"
                if (Http.site(url, 700) == "tv") found.add(n to url)
            }
        }
        pool.shutdown()
        pool.awaitTermination(20, TimeUnit.SECONDS)
        pool.shutdownNow()
        return found.sortedBy { it.first }.map { it.second }
    }
}

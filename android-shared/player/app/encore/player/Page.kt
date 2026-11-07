package app.encore.player

import org.json.JSONObject

/**
 * The app's web page, as the shared player sees it (each app's NativeEvents is one). The page decides what plays and holds
 * the queue; the player asks it for the next or previous one, and casting's buttons go to it.
 *
 * This folder (android-shared/player) is compiled into both apps, Encore (android/) and Encore TV (android-tv/): the
 * player underneath both. It never uses an app's own classes or resources (R): what differs is handed in.
 */
interface Page {
    /** The page is open (the app's window, with the page loaded): it can be asked. */
    val open: Boolean

    /** A message to the page (on the main thread, if it's open). */
    fun emit(msg: JSONObject)

    /** One of the page's own buttons: "next", "previous". */
    fun command(name: String) = emit(JSONObject().put("type", "command").put("name", name))
}

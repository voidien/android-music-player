package app.encore.player

import androidx.media3.common.ForwardingPlayer
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi

/**
 * The player the session (the notification, the lock screen, headphones, the car, the TV remote) talks to: the app's own
 * player, with next and previous always there. The queue is the page's, so when this player doesn't hold the one to go
 * to, the page is asked.
 *
 * holdsQueue: the app's player is handed what's coming too (music: the songs ahead, so they play on with the screen off),
 * and goes to them itself. Without it (Encore TV: one video at a time) next and previous always ask the page.
 */
@UnstableApi
class PagePlayer(player: Player, private val page: Page, private val holdsQueue: Boolean) : ForwardingPlayer(player) {
    private val extra = listOf(
        Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM,
        Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM,
    )

    override fun getAvailableCommands(): Player.Commands =
        super.getAvailableCommands().buildUpon().addAll(*extra.toIntArray()).build()

    override fun isCommandAvailable(command: Int) = command in extra || super.isCommandAvailable(command)

    // Listeners (the session, and through it the notification and the player's controls) are told the wrapped player's
    // own commands when they change, and with the last thing loaded that has no "next": the > button went grey. So after
    // those, they hear ours too. This listener is kept the last one on the wrapped player, so it has the final word.
    private val heard = mutableListOf<Player.Listener>()
    private val ourCommands = object : Player.Listener {
        override fun onAvailableCommandsChanged(availableCommands: Player.Commands) {
            val ours = this@PagePlayer.getAvailableCommands()
            for (l in heard.toList()) l.onAvailableCommandsChanged(ours)
        }
    }

    override fun addListener(listener: Player.Listener) {
        super.addListener(listener)
        heard.add(listener)
        wrappedPlayer.removeListener(ourCommands)
        wrappedPlayer.addListener(ourCommands)
    }

    override fun removeListener(listener: Player.Listener) {
        heard.remove(listener)
        super.removeListener(listener)
    }

    override fun seekToNext() = goNext()
    override fun seekToNextMediaItem() = goNext()

    private fun goNext() {
        when (next(holdsQueue, hasNextMediaItem(), page.open)) {
            Go.HERE -> super.seekToNextMediaItem()
            Go.PAGE -> page.command("next")
            else -> {}
        }
    }

    override fun seekToPrevious() = goPrevious()
    override fun seekToPreviousMediaItem() = goPrevious()

    private fun goPrevious() {
        when (previous(holdsQueue, currentPosition, hasPreviousMediaItem(), page.open, isCurrentMediaItemLive)) {
            Go.HERE -> super.seekToPreviousMediaItem()
            Go.PAGE -> page.command("previous")
            Go.START -> seekTo(0)
            Go.NOWHERE -> {}
        }
    }

    /** Where next or previous goes: the one before or after in this player, the page's, back to the start, nowhere. */
    enum class Go { HERE, PAGE, START, NOWHERE }

    companion object {
        /** Next: the next one held here first (music), else the page's; with the page closed and nothing held, nothing. */
        fun next(holdsQueue: Boolean, hasNext: Boolean, pageOpen: Boolean): Go = when {
            holdsQueue && hasNext -> Go.HERE
            pageOpen -> Go.PAGE
            else -> Go.NOWHERE
        }

        /** Previous: more than 5 s in, back to the start; else the page's (it knows what played before), else the one
         *  held here before this (music, the page closed), else the start. Anything live (a Live TV channel above all):
         *  the page's, the channel before ("more than 5 s in" is always true there, and took it back to the start of
         *  what's kept: the UI audit's change 9, Encore TV app 1.0.190). */
        fun previous(holdsQueue: Boolean, positionMs: Long, hasPrevious: Boolean, pageOpen: Boolean, live: Boolean = false): Go = when {
            live && pageOpen -> Go.PAGE
            positionMs > 5_000 -> Go.START
            pageOpen -> Go.PAGE
            holdsQueue && hasPrevious -> Go.HERE
            else -> Go.START
        }
    }
}

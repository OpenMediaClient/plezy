package io.github.openmediaclient.plezy.shared

import android.app.Activity
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.Display
import io.github.openmediaclient.plezy.TvDetection
import kotlin.math.abs

/** The browsing preference and HDR-exit timer belong to the window, across video players and backend handoffs. */
class WindowDisplayMode(private val activity: Activity) {
  interface Host {
    val windowDisplayMode: WindowDisplayMode
  }

  /** Passed only to a replacement window in this process. A restored task in a new process reads the display afresh. */
  internal data class BrowsingMode(val displayId: Int, val original: Display.Mode, val hdrTypes: Set<Int>)
  internal data class Retained(val browsing: BrowsingMode, val restoreAt: Long, val windowModeId: Int, val menuModeId: Int)

  companion object {
    // Surface teardown clears HDR before the rate switch. Combining both in one HDMI renegotiation
    // can blank some sink chains for 8–30 seconds (#2172).
    private const val HDR_EXIT_MS = 400L

    internal fun beforePlayback(context: Context, initialize: () -> Boolean) {
      val owner = (context as? Host)?.windowDisplayMode
      if (owner == null) initialize() else owner.preparePlayback(initialize)
    }
  }

  private val handler = Handler(Looper.getMainLooper())
  private var browsing: BrowsingMode? = null
  private var menuMode: Display.Mode? = null
  private var restoreAt = 0L
  private var restoreToMenu = true
  private val finishRestore = Runnable {
    restoreAt = 0L
    request(restorePreference())
  }
  private var closed = false
  private var preparing: FrameRateManager? = null
  private val waiting = mutableListOf<() -> Boolean>()

  @Suppress("DEPRECATION")
  private fun display(): Display? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) activity.display else activity.windowManager.defaultDisplay

  internal fun startBrowsing(retained: Retained?) {
    if (!TvDetection.isTv(activity)) return
    val display = display() ?: return
    val modes = display.supportedModes
    val previous = retained?.browsing?.takeIf {
      it.displayId == display.displayId &&
        it.original in modes &&
        (display.mode == it.original || display.mode.modeId == retained.windowModeId || display.mode.modeId == retained.menuModeId)
    }
    val base = previous ?: BrowsingMode(display.displayId, display.mode, display.currentHdrTypes().toSet())
    browsing = base
    val original = base.original
    // An already-fast system default needs no window override. Prefer a fast mode that also carries every
    // original HDR format, when the platform reports that per mode (Android 14+).
    menuMode = if (original.refreshRate < 59f) {
      modes.filter {
        it.physicalWidth == original.physicalWidth &&
          it.physicalHeight == original.physicalHeight &&
          it.refreshRate >= 50f &&
          it.refreshRate > original.refreshRate
      }.minWithOrNull(
        compareByDescending<Display.Mode> { it.preservesHdr(base.hdrTypes) == true }
          .thenBy { abs(it.refreshRate - 60f) }
      )
    } else {
      null
    }
    if (previous != null && retained.restoreAt > SystemClock.uptimeMillis() && modes.any { it.modeId == retained.windowModeId }) {
      request(retained.windowModeId)
      scheduleRestore(retained.restoreAt)
    } else {
      request(menuMode?.modeId ?: 0)
    }
  }

  private fun Display.Mode.preservesHdr(types: Set<Int>): Boolean? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
    runCatching { supportedHdrTypes.toSet().containsAll(types) }.getOrNull()
  } else {
    null
  }

  internal fun retain(): Retained? = browsing?.let { Retained(it, restoreAt, activity.window.attributes.preferredDisplayModeId, menuMode?.modeId ?: 0) }

  private fun restorePreference(): Int {
    if (!restoreToMenu) return 0
    val menu = menuMode ?: return 0
    val display = display() ?: return 0
    return if (display.displayId == browsing?.displayId && menu in display.supportedModes) menu.modeId else 0
  }

  private fun request(id: Int) {
    if (closed) return
    val window = activity.window
    val attrs = window.attributes
    if (attrs.preferredDisplayModeId == id) return
    PlayerDebugLog.d("WindowDisplayMode") { "preferredDisplayModeId=${attrs.preferredDisplayModeId} -> $id" }
    attrs.preferredDisplayModeId = id
    window.attributes = attrs
  }

  internal fun cancelRestore() {
    handler.removeCallbacks(finishRestore)
    restoreAt = 0L
  }

  private fun scheduleRestore(at: Long) {
    restoreAt = at
    handler.postAtTime(finishRestore, at)
  }

  internal fun restore(afterHdr: Boolean, toMenu: Boolean = true) {
    // A retiring player may still clear the window while its successor waits to probe HDR.
    // That preparation restores the menu itself if the successor is cancelled.
    if (closed || preparing != null) return
    restoreToMenu = toMenu
    if (activity.window.attributes.preferredDisplayModeId == restorePreference()) {
      cancelRestore()
      return
    }
    // Duplicate clears from Dart and native dispose must leave the original HDR deadline intact.
    if (restoreAt != 0L) return
    if (afterHdr) scheduleRestore(SystemClock.uptimeMillis() + HDR_EXIT_MS) else finishRestore.run()
  }

  private fun preparePlayback(initialize: () -> Boolean) {
    if (preparing != null) {
      waiting += initialize
      return
    }
    val base = browsing
    val menu = menuMode
    if (closed || base == null || menu == null || base.hdrTypes.isEmpty()) {
      initialize()
      return
    }
    val display = display()
    val request = activity.window.attributes.preferredDisplayModeId
    if (display == null ||
      display.displayId != base.displayId ||
      base.original !in display.supportedModes ||
      (request != menu.modeId && restoreAt == 0L)
    ) {
      initialize()
      return
    }
    // Older SHIELDs only expose HDR types for the active mode. If the menu switch is still in flight, keep the
    // known playback-capable mode. On newer TVs we can check the menu even before HDMI has landed on it.
    val currentPreservesHdr = display.currentHdrTypes().toSet().containsAll(base.hdrTypes)
    val menuPreservesHdr = menu.preservesHdr(base.hdrTypes) ?: (display.mode.modeId == menu.modeId && currentPreservesHdr)
    if (menuPreservesHdr && currentPreservesHdr) {
      initialize()
      return
    }
    // Both backends probe HDR and Dolby Vision during initialization, before content matching (which can be off).
    // Restore this TV's original mode first, then let the backend read what the display actually accepted.
    cancelRestore()
    val manager = FrameRateManager(activity, handler)
    preparing = manager
    waiting += initialize
    manager.switchToPlaybackMode(base.original) {
      preparing = null
      val callbacks = waiting.toList()
      waiting.clear()
      // Dispose/detach can invalidate initialization while HDMI is switching. Return to the menu
      // when all waiters gave up, without undoing a successor that took ownership.
      val started = callbacks.map { it() }
      if (started.none { it }) restore(afterHdr = false)
    }
  }

  internal fun close() {
    closed = true
    cancelRestore()
    preparing?.releasePending()
  }
}

@Suppress("DEPRECATION")
internal fun Display.currentHdrTypes(): IntArray {
  if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
    runCatching { mode.supportedHdrTypes }
      .onSuccess { return it }
      .onFailure { Log.w("DisplayHdr", "Failed to query mode HDR types", it) }
  }
  return runCatching { hdrCapabilities?.supportedHdrTypes }.onFailure {
    Log.w("DisplayHdr", "Failed to query display HDR capabilities", it)
  }.getOrNull() ?: intArrayOf()
}

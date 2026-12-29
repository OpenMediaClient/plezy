package io.github.openmediaclient.plezy.shared

import android.app.Activity
import android.content.pm.PackageManager
import android.hardware.display.DisplayManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Display
import io.github.openmediaclient.plezy.exoplayer.DoviBridge
import java.time.Duration
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class WindowDisplayModeTest {
  private val film = mode(11, 3840, 2160, 24000f / 1001)
  private val menu = mode(12, 3840, 2160, 60000f / 1001)

  private fun show(current: Display.Mode, vararg offered: Display.Mode) {
    setDisplayModes(Display.DEFAULT_DISPLAY, current.modeId, *offered)
    idle(0)
  }

  private fun idle(ms: Long) = shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(ms))

  private fun launch() = Robolectric.buildActivity(MenuTestActivity::class.java).setup()

  private fun manager(a: Activity) = FrameRateManager(a, Handler(Looper.getMainLooper()))

  @Before
  fun television() {
    shadowOf(RuntimeEnvironment.getApplication().packageManager).setSystemFeature(PackageManager.FEATURE_LEANBACK, true)
  }

  @Test
  fun lowDefaultGetsFastMenusAndMatchingOffKeepsTheMenuRate() {
    show(film, film, menu)
    val a = launch().get()
    assertEquals(menu.modeId, a.requested)
    show(menu, film, menu)
    var ready = false
    WindowDisplayMode.beforePlayback(a) {
      ready = true
      true
    }
    assertTrue(ready)
    assertEquals(menu.modeId, a.requested)

    val manager = manager(a)
    manager.setVideoFrameRate(film.refreshRate, 0L, 0L) {}
    assertEquals(film.modeId, a.requested)
    show(film, film, menu)
    manager.clearVideoFrameRate()
    assertEquals(menu.modeId, a.requested)
  }

  @Test
  fun restoresFastMenuOnReplacementWindowAtOriginalHdrDeadline() {
    val movie = mode(21, 1920, 1080, film.refreshRate)
    show(film, film, menu, movie)
    val activity = launch()
    val old = activity.get()
    val player = manager(old)
    player.setVideoFrameRate(film.refreshRate, 0L, 0L, 1920, 1080, matchResolution = true) {}
    show(movie, film, menu, movie)
    val deadline = SystemClock.uptimeMillis() + 400
    player.clearVideoFrameRate(hdrActive = true)
    idle(200)
    player.clearVideoFrameRate(hdrActive = true)
    val replacement = activity.recreate().get()
    assertEquals(movie.modeId, replacement.requested)
    idle(deadline - SystemClock.uptimeMillis() - 1)
    assertEquals(movie.modeId, replacement.requested)
    idle(1)
    assertEquals(menu.modeId, replacement.requested)
    assertEquals(movie.modeId, old.requested)
  }

  @Test
  fun newPlayerSwitchCancelsAnotherPlayersDeferredRestore() {
    show(film, film, menu)
    val a = launch().get()
    val old = manager(a)
    old.setVideoFrameRate(film.refreshRate, 0L, 0L) {}
    old.clearVideoFrameRate(hdrActive = true)
    val next = manager(a)
    next.setVideoFrameRate(film.refreshRate, 0L, 0L) {}
    idle(500)
    assertEquals(film.modeId, a.requested)
    next.clearVideoFrameRate()
    assertEquals(menu.modeId, a.requested)
  }

  @Test
  fun restoredTaskChoosesTheNewSystemResolutionEvenWhenOld4kModeIsStillAvailable() {
    show(film, film, menu)
    val activity = launch()
    assertEquals(menu.modeId, activity.get().requested)
    val state = Bundle()
    activity.pause().saveInstanceState(state).stop().destroy()

    val film1080 = mode(21, 1920, 1080, 24f)
    val fast1080 = mode(22, 1920, 1080, 60f)
    show(film1080, film, menu, film1080, fast1080)
    val restored = Robolectric.buildActivity(MenuTestActivity::class.java).create(state).start().resume().get()
    assertEquals(fast1080.modeId, restored.requested)
  }

  @Test
  fun aFastDefaultAndANonTvNeedNoMenuOverride() {
    show(menu, film, menu)
    val activity = launch()
    assertEquals(0, activity.get().requested)
    activity.pause().stop().destroy()
    show(film, film, menu)
    val pm = shadowOf(RuntimeEnvironment.getApplication().packageManager)
    pm.setSystemFeature(PackageManager.FEATURE_LEANBACK, false)
    pm.setSystemFeature(PackageManager.FEATURE_TOUCHSCREEN, true)
    assertEquals(0, launch().get().requested)
  }

  @Test
  fun prefersACompatible50HzMenuToAnSdrOnly60HzMode() {
    val hdr = Display.HdrCapabilities.HDR_TYPE_HDR10
    val filmHdr = hdrMode(11, 24f, hdr)
    val fastHdr = hdrMode(13, 50f, hdr)
    show(filmHdr, filmHdr, menu, fastHdr)
    val a = launch().get()
    assertEquals(fastHdr.modeId, a.requested)
    show(fastHdr, filmHdr, menu, fastHdr)
    var ready = false
    WindowDisplayMode.beforePlayback(a) {
      ready = true
      true
    }
    assertTrue(ready)
    assertEquals(fastHdr.modeId, a.requested)
  }

  @Test
  fun backgroundSuspendReleasesTheWindowAndBackRestoresTheMenu() {
    show(film, film, menu)
    val a = launch().get()
    val manager = manager(a)
    manager.setVideoFrameRate(film.refreshRate, 0L, 0L) {}
    manager.clearVideoFrameRate(hdrActive = true, restoreMenu = false)
    idle(400)
    assertEquals(0, a.requested)
    // This player can resume in place, without a new initialize or a frame-rate match.
    manager.clearVideoFrameRate()
    assertEquals(menu.modeId, a.requested)
  }

  @Test
  fun anAbandonedHdrPreparationRestoresTheMenu() {
    val filmHdr = hdrMode(film.modeId, film.refreshRate, Display.HdrCapabilities.HDR_TYPE_HDR10)
    show(filmHdr, filmHdr, menu)
    val a = launch().get()
    show(menu, filmHdr, menu)
    var completed = false
    WindowDisplayMode.beforePlayback(a) {
      completed = true
      false // The player was disposed while HDMI was switching.
    }
    assertEquals(filmHdr.modeId, a.requested)
    show(filmHdr, filmHdr, menu)
    idle(2000)
    assertTrue(completed)
    assertEquals(menu.modeId, a.requested)
  }

  @Test
  fun playerHandoffKeepsTheMatchedModeUntilTheSuccessorExits() {
    show(film, film, menu)
    val a = launch().get()
    val old = manager(a)
    old.setVideoFrameRate(film.refreshRate, 0L, 0L) {}
    old.releasePending()
    idle(500)
    assertEquals(film.modeId, a.requested)
    manager(a).clearVideoFrameRate()
    assertEquals(menu.modeId, a.requested)
  }

  @Test
  @Config(sdk = [30, 35])
  fun sdrOnlyFastMenusReturnToHdrAndDolbyVisionBeforeEitherBackendProbes() {
    val hdr = Display.HdrCapabilities.HDR_TYPE_HDR10
    val dv = Display.HdrCapabilities.HDR_TYPE_DOLBY_VISION
    val filmHdr = if (Build.VERSION.SDK_INT >= 34) hdrMode(11, film.refreshRate, hdr, dv) else film
    fun showMode(current: Display.Mode) {
      show(current, filmHdr, menu)
      if (Build.VERSION.SDK_INT < 34) {
        val display = RuntimeEnvironment.getApplication().getSystemService(DisplayManager::class.java)!!.getDisplay(Display.DEFAULT_DISPLAY)
        val hdrTypes = if (current == filmHdr) intArrayOf(hdr, dv) else intArrayOf()
        shadowOf(display).setDisplayHdrCapabilities(0, 1000f, 500f, 0f, *hdrTypes)
        idle(0)
      }
    }

    showMode(filmHdr)
    val a = launch().get()
    assertEquals(menu.modeId, a.requested)
    showMode(menu)
    assertFalse(DoviBridge.displaySupportsHdr(a))

    var initialized = false
    WindowDisplayMode.beforePlayback(a) {
      assertTrue(DoviBridge.displaySupportsHdr(a))
      assertTrue(DoviBridge.displaySupportsDolbyVision(a))
      initialized = true
      true
    }
    assertEquals(film.modeId, a.requested)
    assertFalse(initialized)
    // A late clear from the retiring backend cannot interrupt the switch for its successor.
    manager(a).clearVideoFrameRate()
    assertEquals(film.modeId, a.requested)
    showMode(filmHdr)
    idle(2000)
    assertTrue(initialized)

    manager(a).clearVideoFrameRate(hdrActive = true)
    idle(400)
    assertEquals(menu.modeId, a.requested)
  }
}

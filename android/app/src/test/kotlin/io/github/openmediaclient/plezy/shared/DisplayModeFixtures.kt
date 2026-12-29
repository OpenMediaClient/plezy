package io.github.openmediaclient.plezy.shared

import android.app.Activity
import android.os.Bundle
import android.view.Display
import org.robolectric.shadows.ShadowDisplayManager

/** Display.Mode's constructor is hidden; Robolectric runs on the real class. */
internal fun mode(id: Int, width: Int, height: Int, refreshRate: Float): Display.Mode = Display.Mode::class.java
  .getDeclaredConstructor(Int::class.java, Int::class.java, Int::class.java, Float::class.java)
  .newInstance(id, width, height, refreshRate)

/**
 * Puts [displayId] on [currentModeId] among [modes] and delivers the
 * resulting `onDisplayChanged`, the way a real mode switch does. The mode
 * list goes through the public shadow API (which also fills the
 * app-visible list on API 35+); the current mode id only through the
 * shadow's package-private display-config path.
 */
internal fun setDisplayModes(displayId: Int, currentModeId: Int, vararg modes: Display.Mode) {
  ShadowDisplayManager.setSupportedModes(displayId, *modes)
  val changeDisplay = ShadowDisplayManager::class.java
    .getDeclaredMethod("changeDisplay", Int::class.java, java.util.function.Consumer::class.java)
    .apply { isAccessible = true }
  changeDisplay.invoke(
    null,
    displayId,
    java.util.function.Consumer<Any> { config ->
      config.javaClass.getField("modeId").setInt(config, currentModeId)
      config.javaClass.getField("supportedModes").set(config, arrayOf(*modes))
    }
  )
}

internal fun hdrMode(id: Int, hz: Float, vararg types: Int): Display.Mode = Display.Mode::class.java
  .getDeclaredConstructor(Int::class.java, Int::class.java, Int::class.java, Float::class.java, FloatArray::class.java, IntArray::class.java)
  .newInstance(id, 3840, 2160, hz, floatArrayOf(), types)

internal class MenuTestActivity :
  Activity(),
  WindowDisplayMode.Host {
  override val windowDisplayMode = WindowDisplayMode(this)
  val requested get() = window.attributes.preferredDisplayModeId

  // A visual context in the headless test app, including when Robolectric shares its application context.
  @Suppress("DEPRECATION")
  override fun getDisplay(): Display = windowManager.defaultDisplay

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    windowDisplayMode.startBrowsing(lastNonConfigurationInstance as? WindowDisplayMode.Retained)
  }

  override fun onRetainNonConfigurationInstance(): Any? = windowDisplayMode.retain()

  override fun onDestroy() {
    super.onDestroy()
    windowDisplayMode.close()
  }
}

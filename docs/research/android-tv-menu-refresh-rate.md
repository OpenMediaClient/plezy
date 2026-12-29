# Android TV menu refresh rate after playback

The low-default TV report applies to OpenMediaClient’s Flutter checkout at `9d9261da`. The fork hands display control back to Android when the movie ends. Upstream’s Kotlin patch `552f214f` requests a fast menu explicitly. It fixes the reported round trip, but it fails three playback and lifecycle checks that passed on its parent `7a689d9c`. The patch is unsuitable for a direct port. [Flutter checkout](https://github.com/OpenMediaClient/plezy/tree/9d9261da381d8e068c149d971f1d677b4f8321ba) · [Upstream patch](https://github.com/edde746/plezy/pull/3250/files)

## Why the menus can stay at film cadence

On normal player exit, the Flutter screen calls `clearVideoFrameRate()`. Its Android manager clears the movie’s window preference immediately for SDR and after 400 ms for HDR. It writes mode ID `0`. Android defines this as giving the window no preference, so a SHIELD configured for 23.976 Hz can show menus at that rate even after the movie’s preference was successfully cleared. The fork’s restore tests explicitly expect zero. A separate mpv video-surface frame-rate vote is cleared when playback stops. [Flutter exit](https://github.com/OpenMediaClient/plezy/blob/9d9261da381d8e068c149d971f1d677b4f8321ba/lib/screens/video_player_screen.dart#L2590-L2599) · [Android restore](https://github.com/OpenMediaClient/plezy/blob/9d9261da381d8e068c149d971f1d677b4f8321ba/android/app/src/main/kotlin/io/github/openmediaclient/plezy/shared/FrameRateManager.kt#L99-L141) · [Restore tests](https://github.com/OpenMediaClient/plezy/blob/9d9261da381d8e068c149d971f1d677b4f8321ba/android/app/src/test/kotlin/io/github/openmediaclient/plezy/shared/FrameRateManagerRestoreTest.kt#L34-L59) · [Surface vote](https://github.com/OpenMediaClient/plezy/blob/9d9261da381d8e068c149d971f1d677b4f8321ba/android/app/src/main/kotlin/io/github/openmediaclient/plezy/mpv/SurfaceFrameRateVote.kt#L79-L99) · [Android window API](https://developer.android.com/reference/android/view/WindowManager.LayoutParams#preferredDisplayModeId)

An independent Robolectric API 35 probe ran the fork’s production manager with two 4K modes, 23.976 and 59.94 Hz. For each of SDR and HDR it asserted the movie mode, cleared it and read back the actual window request. The manager wrote zero in both cases. Resolving that request to a simulated 23.976 Hz system default failed the expected 59.94 Hz menu assertion on two runs. Changing only the simulated default to 59.94 Hz made both assertions pass. The HDR case also checked that the movie preference was still present at 399 ms. This measures the window request and models the downstream HDMI choice. [Matching logic](https://github.com/OpenMediaClient/plezy/blob/9d9261da381d8e068c149d971f1d677b4f8321ba/android/app/src/main/kotlin/io/github/openmediaclient/plezy/shared/FrameRateManager.kt#L304-L359) · [Android window API](https://developer.android.com/reference/android/view/WindowManager.LayoutParams#preferredDisplayModeId)

The submitted change sets a TV menu preference at launch and restores it on playback exit. It keeps current modes at 59 Hz or higher. For a slower mode it picks the same-resolution candidate of at least 50 Hz closest to 60 Hz, or zero if there is none. The author reports measuring 4K menus at 59.94 Hz, the movie at 23.976 Hz, and menus back at 59.94 Hz over HDMI on a SHIELD. With matching off, the author measured 59.94 Hz throughout. Android treats a mode ID as a request and documents it as appropriate when a TV app needs a non-seamless switch. The physical result is specific to the tested setup. [Author’s test](https://github.com/edde746/plezy/pull/3250) · [Mode selection](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/app/src/main/kotlin/com/edde746/plezy/PlezyActivity.kt#L99-L115) · [Android frame-rate guide](https://developer.android.com/media/optimize/performance/frame-rate#setframerate-vs-preferreddisplaymodeid)

The related Flutter PR #2855 addresses *when* the old window preference is cleared. It holds the player route while HDMI renegotiates so the underlying page can appear after the switch. Completing that transition still leaves the system to select the browsing rate. A Flutter implementation of a high menu rate would have to account for both mpv and ExoPlayer, including their deliberate preservation of the playback mode during a backend handoff. [Flutter PR #2855](https://github.com/edde746/plezy/pull/2855) · [mpv teardown](https://github.com/OpenMediaClient/plezy/blob/9d9261da381d8e068c149d971f1d677b4f8321ba/android/app/src/main/kotlin/io/github/openmediaclient/plezy/mpv/MpvPlayerCore.kt#L3349-L3356) · [ExoPlayer teardown](https://github.com/OpenMediaClient/plezy/blob/9d9261da381d8e068c149d971f1d677b4f8321ba/android/app/src/main/kotlin/io/github/openmediaclient/plezy/exoplayer/ExoPlayerCore.kt#L4351-L4356)

## HDR regression in the submitted change

Some HDMI displays accept HDR at 4K24 and only SDR at 4K60. Epson documents this combination for the Home Cinema 5040UBe. The PR can move the menu from the HDR-capable default to an SDR-only mode. On Android 14 and later Plezy reads the active mode’s HDR types, and on earlier versions it queries the display’s current HDR capabilities. The playback session takes that snapshot once, before selecting the movie mode. It can therefore switch back to a supported 4K24 HDR mode while telling mpv to render SDR. [Epson signal table](https://epson.com/faq/SPT_V11H714020~faq-0000530-plhc5040ub) · [Android HDR API](https://developer.android.com/reference/android/view/Display#getHdrCapabilities()) · [Capability probe](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/mpv/src/main/kotlin/com/edde746/plezy/mpv/DisplayHdr.kt#L17-L24) · [Session snapshot](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/shared/src/commonMain/kotlin/com/edde746/plezy/playback/output/PlaybackOutput.kt#L156-L176) · [mpv HDR output](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/mpv/src/main/kotlin/com/edde746/plezy/mpv/MpvPlayerEngine.kt#L1039-L1051)

An independent JVM probe compiled the patch’s menu-selection expression and its production `OutputPolicy` and `DisplayModeSelector` against the two example modes, with rate matching and HDR enabled. It exercised a 24 fps HDR10 movie and observed the following plan values. The capabilities were fixture inputs. [Selection](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/app/src/main/kotlin/com/edde746/plezy/PlezyActivity.kt#L103-L106) · [Output policy](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/shared/src/commonMain/kotlin/com/edde746/plezy/playback/output/OutputPolicy.kt#L136-L156)

| Starting menu | Matched movie mode | Movie plan permits HDR |
| --- | --- | --- |
| System default, 4K24 with HDR | 4K24 | Yes |
| PR-selected 4K60, SDR only | 4K24 | No |

Derive HDR support from the matched playback mode when the platform exposes per-mode capabilities, or refresh the probe after the mode settles and before making playback decisions that depend on it. A narrower fix could retain the original mode when the faster candidate would remove an HDR capability. A regression test should assert that both inputs above produce HDR playback at 4K24. [Android mode-specific capabilities](https://developer.android.com/reference/android/view/Display.Mode#getSupportedHdrTypes())

## Activity and display changes

**Recreating the activity during HDR exit leaves the new menu at 23.976 Hz.** Back schedules a restore for 400 ms later. If Android saves and recreates the activity within that interval, the saved window preference still identifies the movie. The process has already drawn a frame, so startup copies that preference to the replacement activity even though playback ended. The delayed callback then applies the menu preference to the destroyed activity’s window. Track whether playback still owns the mode and apply any pending restore to the live window. [Window state saved](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/app/src/main/kotlin/com/edde746/plezy/PlezyActivity.kt#L299-L303) · [State reapplied](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/app/src/main/kotlin/com/edde746/plezy/PlezyActivity.kt#L107-L114) · [Delayed callback](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/app/src/main/kotlin/com/edde746/plezy/output/AndroidPlaybackOutput.kt#L240-L252)

**Restoring a saved task can undo a system resolution change.** Suppose Android saves a 4K menu, the process dies, and the user selects 1080p60 on a display that still advertises 4K. Startup computes a 1080p menu mode, then overwrites it with the saved 4K ID solely because the ID is still supported. The restored Home screen requests 4K. On a fresh process, select the menu mode from the current display and resolution. Limit saved playback modes to a surviving playback session. [Saved menu selection](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/app/src/main/kotlin/com/edde746/plezy/PlezyActivity.kt#L103-L114)

## Before and after

The API 35 Robolectric fixture used Android windows, bundles, display modes and the main looper. It compiled each revision’s Android playback output and exercised the activity’s mode-selection and saved-state code in a minimal activity. Mode transitions were supplied by the fixture, and the decoder was stubbed. In the table, a released window resolves to the configured system default. All 46 existing Flutter-fork tests across the native mode selector, switch and restore suites passed in the same environment. [Upstream playback output](https://github.com/edde746/plezy/blob/552f214ff076f8b92838efe2a8299092d78275c1/android/app/src/main/kotlin/com/edde746/plezy/output/AndroidPlaybackOutput.kt#L112-L181) · [Fork tests](https://github.com/OpenMediaClient/plezy/tree/9d9261da381d8e068c149d971f1d677b4f8321ba/android/app/src/test/kotlin/io/github/openmediaclient/plezy/shared)

| Scenario | Upstream parent | Upstream patch |
| --- | --- | --- |
| 23.976 Hz default, matching on, SDR | Menu at 23.976 after Back | 59.94 → 23.976 → 59.94 Hz |
| Same case, HDR supported at both rates | Movie request cleared after the delay | Movie request held at 399 ms, then 59.94 Hz |
| 23.976 Hz default, matching off | System default throughout | 59.94 Hz throughout |
| HDR10 movie, HDR available only at the movie rate | HDR enabled | HDR disabled |
| 59.94 Hz default, activity recreated during HDR exit | New window follows 59.94 Hz default | Old window gets 59.94 Hz, new window requests 23.976 Hz |
| Cold task restoration after changing system resolution to 1080p60 | New window follows 1080p60 default | New window explicitly requests old 4K mode |

The session-local reproducer used these invocations. The first assertion asks whether the fork provides a 59.94 Hz menu on Back.

```text
$ /tmp/plezy-3250-biFmh9/check-fork
fork hdr=true default=23.976025 film=23.976025 afterBackRequest=0 derivedMenuHz=23.976025
fork hdr=false default=23.976025 film=23.976025 afterBackRequest=0 derivedMenuHz=23.976025
Tests run: 2,  Failures: 2

$ HIGH_DEFAULT=true /tmp/plezy-3250-biFmh9/check-fork
OK (2 tests)

$ /tmp/plezy-3250-biFmh9/check-upstream base
Tests run: 6,  Failures: 3

$ /tmp/plezy-3250-biFmh9/check-upstream patch
Tests run: 6,  Failures: 3
```

The upstream runs fail opposite sets of three assertions, as shown in the table. The PR author’s SHIELD measurement is the physical HDMI verification for the ordinary round trip. [Hardware report](https://github.com/edde746/plezy/pull/3250)

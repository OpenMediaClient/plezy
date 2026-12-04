import AVFoundation
import Libmpv
import UIKit
import Flutter
import XCTest

@testable import Plezy

final class ControllablePropertyCore: MpvPlayerCoreBase {
  var nextResult: Result<Void, Error>?
  private(set) var propertyCalls: [(String, String)] = []
  private var pendingCompletion: ((Result<Void, Error>) -> Void)?

  override func setPropertyAsync(
    _ name: String,
    value: String,
    completion: @escaping (Result<Void, Error>) -> Void
  ) {
    propertyCalls.append((name, value))
    if let nextResult {
      self.nextResult = nil
      completion(nextResult)
    } else {
      pendingCompletion = completion
    }
  }

  func finish(_ result: Result<Void, Error>) {
    let completion = pendingCompletion
    pendingCompletion = nil
    completion?(result)
  }
}

final class RecordingMpvPlugin: MpvPluginShared {
  var coreBase: MpvPlayerCoreBase?
  var eventSink: FlutterEventSink?
  var nameToId: [String: Int] = [:]
  private(set) var pauseHookValues: [String] = []

  init(core: MpvPlayerCoreBase?) {
    coreBase = core
  }

  func setPlayerVisible(_ visible: Bool, restoreOnWindowVisible: Bool) {}
  func updatePlayerFrame() {}
  func setPlayerVideoZoom(_ scale: Double) {}

  func didSetPauseProperty(value: String) {
    pauseHookValues.append(value)
  }
}

final class RecordingLifecycleDelegate: MpvPlayerDelegate {
  private(set) var events: [String] = []
  private(set) var properties: [String] = []

  func onPropertyChange(name: String, value: Any?, sourceId: Int64?) {
    properties.append(name)
  }

  func onEvent(name: String, data: [String: Any]?) {
    events.append(name)
  }
}

final class EventOrderRecorder: MpvPlayerDelegate {
  private(set) var events: [(name: String, data: [String: Any]?)] = []
  var onEndFile: (() -> Void)?

  func onPropertyChange(name: String, value: Any?, sourceId: Int64?) {}

  func onEvent(name: String, data: [String: Any]?) {
    events.append((name, data))
    if name == "end-file" { onEndFile?() }
  }
}

final class FakePictureInPictureController: MpvPictureInPictureControlling {
  var isPictureInPicturePossible = false
  private(set) var startCount = 0
  private(set) var stopCount = 0
  private(set) var automaticStartValues: [Bool] = []
  private(set) var invalidateCount = 0

  func startPictureInPicture() { startCount += 1 }
  func stopPictureInPicture() { stopCount += 1 }
  func setAutomaticStart(_ enabled: Bool) { automaticStartValues.append(enabled) }
  func invalidatePlaybackState() { invalidateCount += 1 }
}

final class RecordingPipDelegate: MpvPipDelegate {
  private(set) var events: [String] = []
  var onDidStart: (() -> Void)?
  func pipWillStart() { events.append("willStart") }
  func pipDidStart() {
    onDidStart?()
    events.append("didStart")
  }
  func pipDidStop(restored: Bool) { events.append("didStop:\(restored)") }
  func pipDidFailToStart(error: Error?) { events.append("failed") }
  func pipSetPlaying(_ playing: Bool) {}
  func pipSkip(byInterval seconds: Double, completion: @escaping () -> Void) { completion() }
  var isPipPlaying: Bool { true }
  var pipDuration: Double { 60 }
  var pipPosition: Double { 0 }
}

final class ReleaseTrackingCore: MpvPlayerCoreBase {
  let onDeinit: () -> Void
  init(onDeinit: @escaping () -> Void) {
    self.onDeinit = onDeinit
    super.init()
  }
  deinit { onDeinit() }
}

/// Stands in for `AVAudioSession` behind `MpvAudioSessionActivation`.
final class RecordingAudioSession {
  private let lock = NSLock()
  private var recordedCalls: [String] = []
  private var activatedOnMainThread = false
  /// Held by `activate` until signalled, when set.
  var activationGate: DispatchSemaphore?
  /// Thrown by `activate`, after it is recorded, when set.
  var activationError: Error?

  var calls: [String] {
    lock.lock()
    defer { lock.unlock() }
    return recordedCalls
  }

  var didActivateOnMainThread: Bool {
    lock.lock()
    defer { lock.unlock() }
    return activatedOnMainThread
  }

  var session: MpvAudioSessionActivation.Session {
    .init(
      activate: { [self] in
        activationGate?.wait()
        lock.lock()
        recordedCalls.append("activate")
        activatedOnMainThread = Thread.isMainThread
        lock.unlock()
        if let activationError { throw activationError }
      },
      deactivate: { [self] in
        lock.lock()
        recordedCalls.append("deactivate")
        lock.unlock()
      }
    )
  }
}

final class MpvPlayerContractTests: XCTestCase {
  private let failure = NSError(
    domain: "MpvPlayerContractTests",
    code: 1,
    userInfo: [NSLocalizedDescriptionKey: "controlled failure"]
  )

  func testSharedTransportEmitsSourceQualifiedPayloads() {
    let plugin = RecordingMpvPlugin(core: nil)
    plugin.nameToId["time-pos"] = 27
    var messages: [Any?] = []
    plugin.eventSink = { messages.append($0) }
    let sourceId = Int64.max - 7

    plugin.onPropertyChange(name: "time-pos", value: 12.5, sourceId: sourceId)
    plugin.onPropertyChange(name: "time-pos", value: nil, sourceId: nil)
    plugin.onEvent(
      name: "playback-restart",
      data: ["sourceId": sourceId, "positionSeconds": 12.5]
    )

    XCTAssertEqual(messages.count, 3)
    guard
      let sourcedProperty = messages[0] as? [Any?],
      let preStartProperty = messages[1] as? [Any?],
      let lifecycleEvent = messages[2] as? [String: Any],
      let lifecycleData = lifecycleEvent["data"] as? [String: Any]
    else {
      return XCTFail("Expected property triples and a lifecycle event map")
    }
    XCTAssertEqual(sourcedProperty.count, 3)
    XCTAssertEqual(sourcedProperty[0] as? Int, 27)
    XCTAssertEqual(sourcedProperty[1] as? Double, 12.5)
    XCTAssertEqual(sourcedProperty[2] as? Int64, sourceId)
    XCTAssertEqual(preStartProperty.count, 3)
    XCTAssertNil(preStartProperty[1])
    XCTAssertNil(preStartProperty[2])
    XCTAssertEqual(lifecycleEvent["name"] as? String, "playback-restart")
    XCTAssertEqual(lifecycleData["sourceId"] as? Int64, sourceId)
    XCTAssertEqual(lifecycleData["positionSeconds"] as? Double, 12.5)
  }

  func testSharedSetPropertyMapsSuccessFailureMissingCoreAndInvalidArguments() {
    let core = ControllablePropertyCore()
    let plugin = RecordingMpvPlugin(core: core)

    core.nextResult = .success(())
    let success = invokeSetProperty(plugin, name: "pause", value: "no")
    XCTAssertEqual(success.count, 1)
    XCTAssertNil(success[0])
    XCTAssertEqual(plugin.pauseHookValues, ["no"])

    core.nextResult = .failure(failure)
    let rejected = invokeSetProperty(plugin, name: "pause", value: "yes")
    XCTAssertEqual(rejected.count, 1)
    XCTAssertEqual((rejected[0] as? FlutterError)?.code, "SET_PROPERTY_FAILED")
    XCTAssertEqual(plugin.pauseHookValues, ["no"])

    plugin.coreBase = nil
    let missing = invokeSetProperty(plugin, name: "volume", value: "50")
    XCTAssertEqual(missing.count, 1)
    XCTAssertEqual((missing[0] as? FlutterError)?.code, "NOT_INITIALIZED")

    var invalidResults: [Any?] = []
    plugin.handleSetProperty(
      call: FlutterMethodCall(methodName: "setProperty", arguments: ["name": "pause"])
    ) {
      invalidResults.append($0)
    }
    XCTAssertEqual(invalidResults.count, 1)
    XCTAssertEqual((invalidResults[0] as? FlutterError)?.code, "INVALID_ARGS")
  }

  func testSharedSetPropertyMapsLifecycleCancellationAsNotInitialized() {
    let core = ControllablePropertyCore()
    let plugin = RecordingMpvPlugin(core: core)
    core.nextResult = .failure(MpvLifecycleUnavailableError("controlled cancellation"))

    let cancelled = invokeSetProperty(plugin, name: "volume", value: "50")

    XCTAssertEqual(cancelled.count, 1)
    XCTAssertEqual((cancelled[0] as? FlutterError)?.code, "NOT_INITIALIZED")
  }

  func testRealSetPropertyValidInvalidNonexistentAndPauseCache() {
    let core = MpvAudioPlayerCore()
    XCTAssertTrue(core.initialize())
    defer {
      core.dispose()
      core.queue.sync {}
    }

    XCTAssertSuccess(awaitProperty(core, name: "volume", value: "50"))
    XCTAssertTrue(core.isPaused)

    XCTAssertFailure(awaitProperty(core, name: "pause", value: "not-a-flag"))
    XCTAssertTrue(core.isPaused, "A rejected raw pause write must not change the cache")

    XCTAssertFailure(
      awaitProperty(core, name: "plezy-property-does-not-exist", value: "ignored")
    )
    XCTAssertTrue(core.isPaused)

    XCTAssertSuccess(awaitProperty(core, name: "pause", value: "no"))
    XCTAssertFalse(core.isPaused, "The accepted pause write must commit before completion")
  }

  func testMpvContextsPreferAVFoundationOverAudioUnit() {
    // ao_audiounit remixes 5.1/7.1 to stereo on AirPods (#2264); both the
    // video and the music core must probe AVFoundation first. From iOS 26,
    // ao_spatial precedes it and refuses everything but TrueHD and DTS-HD.
    let core = MpvAudioPlayerCore()
    XCTAssertTrue(core.initialize())
    defer {
      core.dispose()
      core.queue.sync {}
    }

    let expected: String
    if #available(iOS 26, *) {
      expected = "spatial,avfoundation,audiounit"
    } else {
      expected = "avfoundation,audiounit"
    }
    XCTAssertEqual(try awaitGetProperty(core, name: "options/ao").get(), expected)
  }

  func testVideoContextActivatesTheAudioSessionOffTheMainThreadWithoutBlockingItsCaller() {
    let session = RecordingAudioSession()
    let gate = DispatchSemaphore(value: 0)
    session.activationGate = gate
    let activation = MpvAudioSessionActivation(session: session.session)

    // Returns while the activation is still held: the main thread, where the
    // player screen is opening, never waits for the audio server.
    activation.contextWillBeCreated(activating: true)
    XCTAssertEqual(session.calls, [])

    gate.signal()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate"])
    XCTAssertFalse(session.didActivateOnMainThread)
  }

  func testLastMpvContextDeactivatesTheAudioSessionAVideoContextActivated() {
    // A video core whose open failed, or whose file had no audio, never opens
    // the audio output that would deactivate the session.
    let session = RecordingAudioSession()
    let activation = MpvAudioSessionActivation(session: session.session)

    activation.contextWillBeCreated(activating: true)
    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate", "deactivate"])

    // Nothing is left to deactivate for a later music core.
    activation.contextWillBeCreated(activating: false)
    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate", "deactivate"])
  }

  func testAudioSessionStaysActiveWhileAnotherMpvContextIsAlive() {
    let session = RecordingAudioSession()
    let activation = MpvAudioSessionActivation(session: session.session)

    // A video core replaced by another: the old one is destroyed after the
    // new one exists.
    activation.contextWillBeCreated(activating: true)
    activation.contextWillBeCreated(activating: true)
    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate", "activate"])

    // Music started while the video core was still being torn down must not
    // have its session deactivated under it.
    activation.contextWillBeCreated(activating: false)
    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate", "activate"])

    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate", "activate", "deactivate"])
  }

  func testMusicContextsLeaveTheAudioSessionToMpv() {
    // A music core can exist long before it plays; activating for it would
    // stop other apps' audio with nothing to play.
    let session = RecordingAudioSession()
    let activation = MpvAudioSessionActivation(session: session.session)

    activation.contextWillBeCreated(activating: false)
    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, [])
  }

  func testADeactivationQueuedBehindAnActivationSparesAContextCreatedSince() {
    // A video core torn down while its activation still waits on the audio
    // server, and music started before that activation returns: the music
    // core's output may already have activated the session itself.
    let session = RecordingAudioSession()
    let gate = DispatchSemaphore(value: 0)
    session.activationGate = gate
    let activation = MpvAudioSessionActivation(session: session.session)

    activation.contextWillBeCreated(activating: true)
    activation.contextWasDestroyed()
    activation.contextWillBeCreated(activating: false)
    gate.signal()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate"])

    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate", "deactivate"])
  }

  func testAFailedActivationLeavesTheSessionToWhoeverActivatedIt() {
    // During a call, say: whatever activates the session later (mpv's audio
    // output, the media controls) deactivates it too.
    let session = RecordingAudioSession()
    session.activationError = failure
    let activation = MpvAudioSessionActivation(session: session.session)

    activation.contextWillBeCreated(activating: true)
    activation.contextWasDestroyed()
    activation.queue.sync {}
    XCTAssertEqual(session.calls, ["activate"])
  }

  func testVideoCoreActivatesTheAudioSessionBeforeItsFirstFileAndStillPlays() throws {
    let audioSession = AVAudioSession.sharedInstance()
    // As the app delegate leaves it at launch.
    try audioSession.setCategory(.playback, mode: .default)

    let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
    let window = UIWindow(windowScene: scene)
    let core = MpvPlayerCore()
    XCTAssertTrue(core.initialize(in: window))
    let file = FileManager.default.temporaryDirectory
      .appendingPathComponent("plezy-silence-\(UUID().uuidString).wav")
    defer {
      core.dispose()
      // Waited for on the run loop: a video core's teardown may need the
      // main thread.
      let destroyed = expectation(description: "core destroyed")
      core.queue.async { destroyed.fulfill() }
      wait(for: [destroyed], timeout: 10)
      MpvAudioSessionActivation.shared.queue.sync {}
      // The process-wide session as the app delegate leaves it, for the tests after this one.
      try? audioSession.setCategory(.playback, mode: .default)
      try? FileManager.default.removeItem(at: file)
    }

    // No file is loaded, so mpv has opened no audio output: the mode the
    // output would set can only come from the core's own activation.
    MpvAudioSessionActivation.shared.queue.sync {}
    XCTAssertEqual(audioSession.category, .playback)
    XCTAssertEqual(audioSession.mode, .moviePlayback)

    // The output's own activation, on a session that is already active.
    try silentWav(seconds: 30).write(to: file)
    core.command(["loadfile", file.path])
    XCTAssertSuccess(awaitProperty(core, name: "pause", value: "no"))
    // time-pos is unavailable until the file has loaded.
    var position = 0.0
    let deadline = Date().addingTimeInterval(10)
    while position < 0.5, Date() < deadline {
      pump(0.25)
      if case .success(let value?) = awaitGetProperty(core, name: "time-pos") {
        position = Double(value) ?? 0
      }
    }
    XCTAssertEqual(try awaitGetProperty(core, name: "current-ao").get(), "avfoundation")
    XCTAssertGreaterThanOrEqual(position, 0.5)
  }

  func testMpvContextsKeepAConstantTitle() {
    // mpv's default title is a `media-title` expansion redone on every OSD
    // update, for a window and an audio stream name iPhone and iPad lack.
    // The video and the music core share this context setup.
    let core = MpvAudioPlayerCore()
    XCTAssertTrue(core.initialize())
    defer {
      core.dispose()
      core.queue.sync {}
    }

    XCTAssertEqual(try awaitGetProperty(core, name: "options/title").get(), "mpv")
    XCTAssertEqual(try awaitGetProperty(core, name: "title").get(), "mpv")
  }

  func testPauseIntentUpdatesCacheBeforeAsyncWriteCompletes() {
    let core = MpvAudioPlayerCore()
    XCTAssertTrue(core.initialize())
    defer {
      core.dispose()
      core.queue.sync {}
    }

    let queueEntered = expectation(description: "mpv queue blocked")
    let releaseQueue = DispatchSemaphore(value: 0)
    core.queue.async {
      queueEntered.fulfill()
      releaseQueue.wait()
    }
    wait(for: [queueEntered], timeout: 2)

    let completion = expectation(description: "pause write completed")
    core.setPropertyAsync("pause", value: "no") { result in
      if case .failure(let error) = result {
        XCTFail("Pause write failed: \(error)")
      }
      completion.fulfill()
    }

    XCTAssertFalse(core.isPaused, "The public pause intent must be visible before the native write completes")
    releaseQueue.signal()
    wait(for: [completion], timeout: 2)
  }

  func testPlaybackPositionPollAllowsASlowPropertyReply() throws {
    final class DelayedPositionCore: MpvPlayerCoreBase {
      private var delay: TimeInterval = 2.1

      override func getPropertyAsync(_ name: String, completion: @escaping (Result<String?, Error>) -> Void) {
        DispatchQueue.main.asyncAfter(deadline: .now() + delay) {
          completion(.success("3.25"))
        }
        delay = 0
      }
    }

    XCTAssertEqual(try waitForPlaybackPosition(positionSampling(DelayedPositionCore()), atLeast: 3), 3.25)
  }

  private final class WarmupAudioCore: MpvAudioPlayerCore {
    private var positions: [String]
    private let fallbackPosition: String?
    private(set) var isDisposed = false

    init(positions: [String], fallbackPosition: String? = nil) {
      self.positions = positions
      self.fallbackPosition = fallbackPosition
    }

    override func initialize() -> Bool { true }
    override func command(_ args: [String]) {}

    override func setPropertyAsync(
      _ name: String, value: String, completion: @escaping (Result<Void, Error>) -> Void
    ) {
      completion(.success(()))
    }

    override func getPropertyAsync(_ name: String, completion: @escaping (Result<String?, Error>) -> Void) {
      // A missing fallback leaves requests pending once scripted replies run out.
      let position = positions.isEmpty ? fallbackPosition : positions.removeFirst()
      if let position {
        completion(.success(position))
      }
    }

    override func dispose() {
      isDisposed = true
    }
  }

  func testSilentPlaybackWarmupRetriesWithAFreshCoreAfterAReadTimeout() throws {
    let stalled = WarmupAudioCore(positions: ["0", "0"])
    let ready = WarmupAudioCore(positions: ["3.25"])
    let file = URL(fileURLWithPath: "/silence.wav")
    var attempts = 0

    let core = try warmSilentPlayback(file, timeout: 0.75) {
      attempts += 1
      if attempts == 1 { return stalled }
      XCTAssertTrue(stalled.isDisposed)
      return ready
    }

    XCTAssertTrue(core === ready)
    XCTAssertFalse(ready.isDisposed)
    XCTAssertEqual(attempts, 2)
  }

  func testSilentPlaybackWarmupStopsAfterTwoTimeouts() {
    let file = URL(fileURLWithPath: "/silence.wav")
    var attempts: [WarmupAudioCore] = []

    XCTAssertThrowsError(
      try warmSilentPlayback(file, timeout: 0.05) {
        let core = WarmupAudioCore(positions: attempts.count < 2 ? [] : ["3.25"])
        attempts.append(core)
        return core
      }
    ) { error in
      XCTAssertTrue(error is PropertyReadTimeout)
    }

    XCTAssertEqual(attempts.count, 2)
    XCTAssertTrue(attempts.allSatisfy(\.isDisposed))
  }

  func testSilentPlaybackWarmupFailsWithoutRetryWhenPositionDoesNotAdvance() throws {
    let stationary = WarmupAudioCore(positions: [], fallbackPosition: "0.5")
    let ready = WarmupAudioCore(positions: ["3.25"])
    let file = URL(fileURLWithPath: "/silence.wav")
    var attempts = 0

    let core = try warmSilentPlayback(file, timeout: 0.6) {
      attempts += 1
      return attempts == 1 ? stationary : ready
    }

    XCTAssertNil(core)
    XCTAssertEqual(attempts, 1)
    XCTAssertTrue(stationary.isDisposed)
  }

  private final class ScriptedPlaybackPositions {
    private var uptime: TimeInterval = 0
    private let doubleSpeedAfter: TimeInterval
    private let stopReplyingAfter: TimeInterval
    private var replyDelays: [TimeInterval]
    private(set) var readCount = 0

    init(
      replyDelays: [TimeInterval],
      doubleSpeedAfter: TimeInterval = .infinity,
      stopReplyingAfter: TimeInterval = .infinity
    ) {
      self.replyDelays = replyDelays
      self.doubleSpeedAfter = doubleSpeedAfter
      self.stopReplyingAfter = stopReplyingAfter
    }

    var sampling: PlaybackPositionSampling {
      PlaybackPositionSampling(
        uptime: { self.uptime },
        wait: { self.uptime += $0 },
        read: readPosition
      )
    }

    private func readPosition(timeout: TimeInterval) -> Result<String?, Error> {
      readCount += 1
      let requestedAt = uptime
      let delay = replyDelays.isEmpty ? 0 : replyDelays.removeFirst()
      guard requestedAt < stopReplyingAfter, delay <= timeout else {
        uptime += timeout
        return .failure(PropertyReadTimeout(name: "time-pos"))
      }
      uptime += delay
      let position = 4 + requestedAt + max(0, requestedAt - doubleSpeedAfter)
      return .success(String(position))
    }
  }

  func testDelayedPositionReplyDoesNotMakeNormalPlaybackMeasureAsDoubleSpeed() throws {
    // Delay readiness, the first start read, and both reads after the window ends.
    let positions = ScriptedPlaybackPositions(replyDelays: [3, 0.45, 0, 0, 0.45, 0.45])
    let rate = try measurePlaybackRate(positions.sampling, after: 3)
    XCTAssertEqual(rate, 1, accuracy: 0.1)
    XCTAssertGreaterThanOrEqual(positions.readCount, 5)
  }

  func testDelayedPositionRepliesDoNotHideALateSwitchToDoubleSpeed() throws {
    let positions = ScriptedPlaybackPositions(replyDelays: [0, 0.45, 0, 0, 0.45, 0.45], doubleSpeedAfter: 2)
    let rate = try measurePlaybackRate(positions.sampling, after: 3)
    XCTAssertLessThan(rate, 1.5, "The rate check must reject a late switch to double speed")
  }

  func testRateUsesFreshPositionBeforeWindowEndWhenTheEndReadsTimeOut() throws {
    let positions = ScriptedPlaybackPositions(replyDelays: [], doubleSpeedAfter: 0, stopReplyingAfter: 3)
    let rate = try measurePlaybackRate(positions.sampling, after: 3)
    XCTAssertEqual(rate, 2, accuracy: 0.1)
  }

  // ao_avfoundation queues seconds of audio filtered at the old speed. A Watch
  // Together room pauses, changes its rate and plays; playback must run at the
  // new rate from the paused position, not drift off while that queue drains.
  //
  // Unflushed, mpv's audio clock drops by that queue the moment the write
  // lands, about 3 s on the iOS 26.5 simulator, and playback stays about 4 s
  // behind. Each test checks the position right after the write, then the
  // rate once output has restarted. One wall-clock span measured from before
  // the restart kept failing CI even at 1.5 s: it also carries the restart
  // itself, and the paused flush reads 0.5 s ahead until playback resumes.
  private let speedWriteJumpTolerance: TimeInterval = 1

  func testSpeedWrittenWhilePausedTakesEffectOnPlay() throws {
    let (core, file) = try startSilentPlayback()
    defer { stopSilentPlayback(core, file: file) }

    XCTAssertSuccess(awaitProperty(core, name: "pause", value: "yes"))
    pump(0.5)
    let pausedAt = try timePos(core)
    XCTAssertSuccess(awaitProperty(core, name: "speed", value: "2"))
    let positionAfterWrite = try timePos(core)
    XCTAssertEqual(positionAfterWrite, pausedAt, accuracy: speedWriteJumpTolerance)
    pump(0.5)
    XCTAssertSuccess(awaitProperty(core, name: "pause", value: "no"))
    try assertPlaysAtDoubleSpeed(core, after: positionAfterWrite)
  }

  func testSpeedWrittenWhilePlayingTakesEffectAtOnce() throws {
    let (core, file) = try startSilentPlayback()
    defer { stopSilentPlayback(core, file: file) }

    let changedFrom = try timePos(core)
    XCTAssertSuccess(awaitProperty(core, name: "speed", value: "2"))
    let positionAfterWrite = try timePos(core)
    XCTAssertEqual(positionAfterWrite, changedFrom, accuracy: speedWriteJumpTolerance)
    try assertPlaysAtDoubleSpeed(core, after: positionAfterWrite)
  }

  func testOlderPauseReplyCannotOverwriteNewerUserIntent() {
    let core = ControllablePropertyCore()
    let olderResume = core.beginCachedPauseIntent(false)
    let newerPause = core.beginCachedPauseIntent(true)
    XCTAssertTrue(core.isPaused)

    core.finishCachedPauseIntent(olderResume, result: .success(()))
    XCTAssertTrue(
      core.isPaused,
      "An older resume reply must not overwrite a newer pending pause intent"
    )

    core.finishCachedPauseIntent(newerPause, result: .success(()))
    XCTAssertTrue(core.isPaused)
  }

  func testPauseObservationAndUserIntentResolveInEventOrder() {
    let core = ControllablePropertyCore()
    let olderResume = core.beginCachedPauseIntent(false)

    core.observeCachedPauseForTesting(true)
    core.finishCachedPauseIntent(olderResume, result: .success(()))
    XCTAssertTrue(
      core.isPaused,
      "A native pause observation must invalidate the older resume write's delayed reply"
    )

    let newerResume = core.beginCachedPauseIntent(false)
    core.finishCachedPauseIntent(newerResume, result: .success(()))
    XCTAssertFalse(
      core.isPaused,
      "A user intent created after the native observation must remain authoritative"
    )
  }

  func testPauseObservationRetiresOutOfOrderIntentsForSuccessAndFailure() {
    let newerResults: [Result<Void, Error>] = [
      .success(()),
      .failure(failure),
    ]

    for newerResult in newerResults {
      let core = ControllablePropertyCore()
      let generationOneResume = core.beginCachedPauseIntent(false)
      let generationTwoPause = core.beginCachedPauseIntent(true)

      core.observeCachedPauseForTesting(true)
      core.finishCachedPauseIntent(generationTwoPause, result: newerResult)
      XCTAssertTrue(
        core.isPaused,
        "The observed native pause must survive the newer pending pause's completion"
      )

      core.finishCachedPauseIntent(generationOneResume, result: .success(()))
      XCTAssertTrue(
        core.isPaused,
        "A late older resume must be inert after a newer intent resolves"
      )

      let postObservationResume = core.beginCachedPauseIntent(false)
      core.finishCachedPauseIntent(postObservationResume, result: .success(()))
      XCTAssertFalse(
        core.isPaused,
        "A resume created after the native observation must remain authoritative"
      )
    }
  }

  func testPendingSetPropertyIsCancelledExactlyOnceOnDispose() {
    let core = MpvAudioPlayerCore()
    XCTAssertTrue(core.initialize())

    let queueEntered = expectation(description: "mpv queue blocked")
    let releaseQueue = DispatchSemaphore(value: 0)
    core.queue.async {
      queueEntered.fulfill()
      releaseQueue.wait()
    }
    wait(for: [queueEntered], timeout: 2)

    let completion = expectation(description: "cancelled property completion")
    completion.assertForOverFulfill = true
    var completionCount = 0
    var completionError: Error?
    core.setPropertyAsync("volume", value: "51") { result in
      completionCount += 1
      switch result {
      case .success:
        XCTFail("Disposal must fail an accepted-but-pending property request")
      case .failure(let error):
        completionError = error
      }
      completion.fulfill()
    }

    core.dispose()
    releaseQueue.signal()
    wait(for: [completion], timeout: 2)
    core.queue.sync {}
    XCTAssertEqual(completionCount, 1)
    XCTAssertTrue(completionError is MpvLifecycleUnavailableError)
    let unavailableResult = awaitProperty(core, name: "volume", value: "52")
    XCTAssertFailure(unavailableResult)
    if case .failure(let error) = unavailableResult {
      XCTAssertTrue(error is MpvLifecycleUnavailableError)
    }
  }

  func testRapidAudioCoreReplacementOwnsLifecycleOnce() {
    for _ in 0..<5 {
      autoreleasepool {
        let core = MpvAudioPlayerCore()
        XCTAssertTrue(core.initialize())
        core.dispose()
        core.dispose()
        core.queue.sync {}
        XCTAssertFalse(core.hasActiveMpv)
      }
    }
  }

  func testQueuedDelegateDeliveryIsDroppedAfterTerminalTransition() {
    let core = MpvPlayerCoreBase()
    let delegate = RecordingLifecycleDelegate()
    core.delegate = delegate
    let enqueueAndDispose = {
      core.dispatchDelegateEvent(name: "file-loaded", data: nil)
      core.dispatchDelegateProperty(name: "time-pos", value: 1.0, sourceId: 7)
      XCTAssertTrue(core.beginDisposal())
    }
    if Thread.isMainThread {
      enqueueAndDispose()
    } else {
      DispatchQueue.main.sync(execute: enqueueAndDispose)
    }

    let drained = expectation(description: "main delivery drained")
    DispatchQueue.main.async { drained.fulfill() }
    wait(for: [drained], timeout: 2)
    XCTAssertTrue(delegate.events.isEmpty)
    XCTAssertTrue(delegate.properties.isEmpty)
  }

  func testWakeupContextDoesNotRetainCallbackTarget() {
    let released = expectation(description: "callback target released")
    var core: ReleaseTrackingCore? = ReleaseTrackingCore { released.fulfill() }
    weak var weakCore = core
    let context = MpvWakeupCallbackContext(core: core!)

    core = nil
    wait(for: [released], timeout: 2)
    XCTAssertNil(weakCore)
    context.dispatchWakeup()
    context.detach()
  }

  func testUnavailablePropertyCompletionRunsExactlyOnceOnMainThread() {
    let core = MpvAudioPlayerCore()
    XCTAssertTrue(core.initialize())
    core.dispose()
    core.queue.sync {}

    let completed = expectation(description: "unavailable property completed")
    completed.assertForOverFulfill = true
    var completionCount = 0
    DispatchQueue.global().async {
      core.getPropertyAsync("volume") { result in
        XCTAssertTrue(Thread.isMainThread)
        if case .success = result { XCTFail("Expected unavailable property failure") }
        completionCount += 1
        completed.fulfill()
      }
    }
    wait(for: [completed], timeout: 2)
    XCTAssertEqual(completionCount, 1)
  }

  func testFailedOpenDeliversItsErrorLinesBeforeEndFileWhenTheEventQueueLags() {
    let core = MpvAudioPlayerCore()
    let recorder = EventOrderRecorder()
    core.delegate = recorder
    XCTAssertTrue(core.initialize())
    defer {
      core.dispose()
      core.queue.sync {}
    }

    let missingFile = FileManager.default.temporaryDirectory
      .appendingPathComponent("plezy-missing-\(UUID().uuidString).mkv").path
    let events = eventsOfOpenFailingBehindHeldQueue(core, recorder: recorder, url: missingFile)

    guard let endFile = events.firstIndex(where: { $0.name == "end-file" }) else {
      return XCTFail("No end-file delivered")
    }
    XCTAssertEqual(events[endFile].data?["reason"] as? Int, Int(MPV_END_FILE_REASON_ERROR.rawValue))
    XCTAssertTrue(
      events[..<endFile].contains { isLogLine($0, level: "error", containing: "Failed to open") },
      "The line explaining the failure must reach the delegate before the end-file"
    )
  }

  func testBackgroundedCoreStillDeliversAFailedOpensWarningsAndErrorsOnly() {
    let core = MpvAudioPlayerCore()
    let recorder = EventOrderRecorder()
    core.delegate = recorder
    core.setBackgrounded(true)
    XCTAssertTrue(core.initialize())
    defer {
      core.dispose()
      core.queue.sync {}
    }

    let missingFile = FileManager.default.temporaryDirectory
      .appendingPathComponent("plezy-missing-\(UUID().uuidString).mkv").path
    let events = eventsOfOpenFailingBehindHeldQueue(core, recorder: recorder, url: missingFile)

    guard let endFile = events.firstIndex(where: { $0.name == "end-file" }) else {
      return XCTFail("No end-file delivered")
    }
    XCTAssertTrue(
      events[..<endFile].contains { isLogLine($0, level: "error", containing: "Failed to open") },
      "A failure while backgrounded must keep its explanation"
    )
    let levels = Set(events.compactMap { $0.name == "log-message" ? $0.data?["level"] as? String : nil })
    XCTAssertTrue(
      levels.isSubset(of: ["fatal", "error", "warn"]),
      "Backgrounded, chattier lines stay native: \(levels)"
    )
  }

  func testNormalizedPlaybackDelayStringsPassThroughUnchanged() {
    let core = ControllablePropertyCore()
    let plugin = RecordingMpvPlugin(core: core)
    let values = ["0.25", "-0.5", "0", "0.25"]

    for value in values {
      core.nextResult = .success(())
      let result = invokeSetProperty(plugin, name: "audio-delay", value: value)
      XCTAssertEqual(result.count, 1)
      XCTAssertNil(result[0])
    }
    XCTAssertEqual(core.propertyCalls.map(\.1), values)
  }

  func testNodeConversionBoundsAndDiscardsMalformedSiblings() {
    let core = MpvPlayerCoreBase()
    var valid = mpv_node()
    valid.format = MPV_FORMAT_INT64
    valid.u.int64 = 7
    var malformed = mpv_node()
    malformed.format = MPV_FORMAT_NONE
    var values = [valid, malformed, valid]
    var decoded: Any?

    let valueCount = values.count
    values.withUnsafeMutableBufferPointer { valuesPointer in
      var list = mpv_node_list()
      list.num = Int32(valueCount)
      list.values = valuesPointer.baseAddress
      withUnsafeMutablePointer(to: &list) { listPointer in
        var root = mpv_node()
        root.format = MPV_FORMAT_NODE_ARRAY
        root.u.list = listPointer
        decoded = core.convertNode(root)
      }
    }
    XCTAssertEqual(decoded as? [Int64], [7, 7])

    var oversizedBytes = mpv_byte_array()
    oversizedBytes.size = 16 * 1_024 * 1_024 + 1
    withUnsafeMutablePointer(to: &oversizedBytes) { bytePointer in
      var root = mpv_node()
      root.format = MPV_FORMAT_BYTE_ARRAY
      root.u.ba = bytePointer
      XCTAssertNil(core.convertNode(root))
    }

    var invalidList = mpv_node_list()
    invalidList.num = -1
    withUnsafeMutablePointer(to: &invalidList) { listPointer in
      var root = mpv_node()
      root.format = MPV_FORMAT_NODE_ARRAY
      root.u.list = listPointer
      XCTAssertNil(core.convertNode(root))
    }
    XCTAssertTrue(core.validateSideDataDimensions(width: 3_840, height: 2_160))
    XCTAssertFalse(core.validateSideDataDimensions(width: 0, height: 2_160))
    XCTAssertFalse(core.validateSideDataDimensions(width: 65_536, height: 2_160))
    XCTAssertFalse(core.validateSideDataDimensions(width: 16_384, height: 16_384))
  }

  func testPipStartWaitsForDelegateAndCompletesOnce() {
    let fake = FakePictureInPictureController()
    fake.isPictureInPicturePossible = true
    let controller = MpvPipController(
      controller: fake,
      readiness: { (true, true, true) },
      retryScheduler: { $0() }
    )
    let delegate = RecordingPipDelegate()
    controller.delegate = delegate
    var results: [Bool] = []

    delegate.onDidStart = {
      XCTAssertEqual(results, [true], "Manual result must resolve before delegate suspension")
    }
    controller.startPip { results.append($0) }
    XCTAssertEqual(fake.startCount, 1)
    XCTAssertTrue(results.isEmpty)
    controller.pictureInPictureWillStart()
    controller.pictureInPictureDidStart()
    XCTAssertEqual(Array(delegate.events.prefix(2)), ["willStart", "didStart"])
    XCTAssertEqual(results, [true])

    controller.pictureInPictureDidStart()
    controller.teardown()
    XCTAssertEqual(results, [true])
  }

  func testPipStartWaitsOutTheTurnThatCreatedItsController() {
    // AVKit drops a start issued in the turn that created its controller,
    // with no delegate callback, while PiP already reads as possible (#3016).
    let fake = FakePictureInPictureController()
    var settle: (() -> Void)?
    var retries: [() -> Void] = []
    let controller = MpvPipController(
      controller: fake,
      readiness: { (true, true, true) },
      retryScheduler: { retries.append($0) },
      controllerSettles: { settle = $0 }
    )
    var results: [Bool] = []

    controller.startPip { results.append($0) }
    XCTAssertEqual(fake.startCount, 0, "A start in the creating turn never reports back")
    XCTAssertEqual(retries.count, 1)

    settle?()
    retries[0]()
    XCTAssertEqual(fake.startCount, 1)
    controller.pictureInPictureWillStart()
    controller.pictureInPictureDidStart()
    XCTAssertEqual(results, [true])
  }

  func testRepeatedAutoStartDuringCurrentControllerStartDoesNotRejectDidStart() {
    let fake = FakePictureInPictureController()
    let controller = MpvPipController(
      controller: fake,
      readiness: { (true, true, true) },
      retryScheduler: { $0() }
    )
    let delegate = RecordingPipDelegate()
    controller.delegate = delegate

    controller.setAutoStart(true)
    controller.pictureInPictureWillStart(from: fake)
    controller.setAutoStart(true)
    controller.pictureInPictureDidStart(from: fake)

    XCTAssertEqual(fake.automaticStartValues, [true, true])
    XCTAssertEqual(delegate.events, ["willStart", "didStart"])
    XCTAssertEqual(
      fake.stopCount,
      0,
      "Reasserting an enabled auto-start setting must not reject the in-flight system start"
    )
  }

  func testPipStartTimesOutWithoutDelegateOutcome() {
    let fake = FakePictureInPictureController()
    var timeouts: [() -> Void] = []
    let controller = MpvPipController(
      controller: fake,
      readiness: { (true, true, true) },
      retryScheduler: { $0() },
      startTimeoutScheduler: { timeouts.append($0) }
    )
    var results: [Bool] = []

    controller.startPip { results.append($0) }
    XCTAssertEqual(fake.startCount, 1)
    XCTAssertTrue(results.isEmpty)
    XCTAssertEqual(timeouts.count, 1)

    timeouts[0]()
    XCTAssertEqual(results, [false])
    XCTAssertEqual(fake.stopCount, 1)

    controller.pictureInPictureDidStart()
    controller.pictureInPictureFailedToStart(error: NSError(domain: "late", code: 1))
    XCTAssertEqual(results, [false])
  }

  func testPipTimeoutKeepsTheLayersControllerForTheNextStart() {
    // A second AVKit controller on the same layer crashes once the timed-out
    // one is freed (AVSBDLPlayerControllerKey, #2884).
    let displayLayer = AVSampleBufferDisplayLayer()
    let fake = FakePictureInPictureController()
    var timeouts: [() -> Void] = []
    let controller = MpvPipController(
      controller: fake,
      sampleBufferDisplayLayer: displayLayer,
      readiness: { (true, true, true) },
      retryScheduler: { $0() },
      startTimeoutScheduler: { timeouts.append($0) }
    )
    let delegate = RecordingPipDelegate()
    controller.delegate = delegate
    controller.setAutoStart(true)
    var results: [Bool] = []

    controller.startPip { results.append($0) }
    timeouts[0]()
    XCTAssertEqual(results, [false])
    XCTAssertEqual(fake.stopCount, 1)
    XCTAssertEqual(fake.automaticStartValues, [true])

    controller.pictureInPictureDidStart(from: fake)
    XCTAssertEqual(fake.stopCount, 2, "A late start from the timed-out request must be stopped")
    XCTAssertTrue(delegate.events.isEmpty)

    controller.startPip { results.append($0) }
    XCTAssertEqual(fake.startCount, 2, "The next start must reuse the layer's controller")
    XCTAssertEqual(timeouts.count, 2)

    controller.pictureInPictureWillStart(from: fake)
    controller.pictureInPictureDidStart(from: fake)
    XCTAssertEqual(results, [false, true])
    XCTAssertEqual(delegate.events, ["willStart", "didStart"])

    timeouts[1]()
    XCTAssertEqual(results, [false, true])
    XCTAssertEqual(fake.stopCount, 2)
  }

  func testPipTeardownCancelsRetryAndLateWork() {
    let fake = FakePictureInPictureController()
    var possible = false
    var retries: [() -> Void] = []
    let controller = MpvPipController(
      controller: fake,
      readiness: { (possible, true, true) },
      retryScheduler: { retries.append($0) }
    )
    var results: [Bool] = []

    controller.startPip { results.append($0) }
    XCTAssertEqual(retries.count, 1)
    controller.teardown()
    XCTAssertEqual(results, [false])
    possible = true
    retries.forEach { $0() }
    XCTAssertEqual(fake.startCount, 0)
    XCTAssertEqual(results, [false])
  }

  func testPipFailureAndLateRestoreRemainSingleShot() {
    let fake = FakePictureInPictureController()
    let controller = MpvPipController(
      controller: fake,
      readiness: { (true, true, true) },
      retryScheduler: { $0() }
    )
    let delegate = RecordingPipDelegate()
    controller.delegate = delegate
    var startResults: [Bool] = []

    controller.startPip { startResults.append($0) }
    controller.pictureInPictureWillStart()
    controller.pictureInPictureFailedToStart(error: NSError(domain: "test", code: 1))
    controller.pictureInPictureFailedToStart(error: NSError(domain: "test", code: 2))
    XCTAssertEqual(startResults, [false])
    XCTAssertEqual(delegate.events.filter { $0 == "failed" }.count, 1)

    controller.startPip { startResults.append($0) }
    controller.pictureInPictureWillStart()
    controller.pictureInPictureDidStart()
    XCTAssertEqual(startResults, [false, true])

    var restoreResults: [Bool] = []
    controller.restoreUserInterface { restoreResults.append($0) }
    controller.teardown()
    controller.restoreUserInterface { restoreResults.append($0) }
    XCTAssertEqual(restoreResults, [true, false])
  }

  private func invokeSetProperty(
    _ plugin: RecordingMpvPlugin,
    name: String,
    value: String
  ) -> [Any?] {
    var results: [Any?] = []
    plugin.handleSetProperty(
      call: FlutterMethodCall(
        methodName: "setProperty",
        arguments: ["name": name, "value": value]
      )
    ) {
      results.append($0)
    }
    return results
  }

  /// Opens `url` while `core`'s event queue is held and releases the queue
  /// only once mpv has posted END_FILE, so the end-file and the lines logged
  /// before it are all pending when the drain runs: the lag under which mpv
  /// hands END_FILE out first. Returns the events delivered through the
  /// end-file.
  private func eventsOfOpenFailingBehindHeldQueue(
    _ core: MpvPlayerCoreBase,
    recorder: EventOrderRecorder,
    url: String
  ) -> [(name: String, data: [String: Any]?)] {
    guard let observer = core.createClientForTesting() else {
      XCTFail("No second mpv client")
      return []
    }
    defer { mpv_destroy(observer) }

    let queueHeld = expectation(description: "mpv queue held")
    let releaseQueue = DispatchSemaphore(value: 0)
    core.queue.async {
      queueHeld.fulfill()
      releaseQueue.wait()
    }
    wait(for: [queueHeld], timeout: 2)

    let endFileDelivered = expectation(description: "end-file delivered")
    endFileDelivered.assertForOverFulfill = false
    recorder.onEndFile = { endFileDelivered.fulfill() }
    core.command(["loadfile", url])
    var endFilePosted = false
    while !endFilePosted, let event = mpv_wait_event(observer, 5), event.pointee.event_id != MPV_EVENT_NONE {
      endFilePosted = event.pointee.event_id == MPV_EVENT_END_FILE
    }
    releaseQueue.signal()
    XCTAssertTrue(endFilePosted, "mpv never ended the file")
    wait(for: [endFileDelivered], timeout: 5)
    return recorder.events
  }

  private func isLogLine(
    _ event: (name: String, data: [String: Any]?),
    level: String,
    containing text: String
  ) -> Bool {
    event.name == "log-message" && event.data?["level"] as? String == level
      && (event.data?["text"] as? String)?.contains(text) == true
  }

  /// Plays silence through ao_avfoundation until the renderer's read-ahead is full.
  private func startSilentPlayback() throws -> (MpvAudioPlayerCore, URL) {
    let file = FileManager.default.temporaryDirectory
      .appendingPathComponent("plezy-silence-\(UUID().uuidString).wav")
    // Budget for 20 s of warm-up at 1x, 10 s of readiness and the rate
    // window at 2x, plus headroom for the surrounding property calls.
    try silentWav(seconds: 75).write(to: file)
    do {
      let core = try XCTUnwrap(
        warmSilentPlayback(file),
        "Silent playback did not advance far enough to fill the audio buffer"
      )
      XCTAssertEqual(try awaitGetProperty(core, name: "current-ao").get(), "avfoundation")
      return (core, file)
    } catch {
      try? FileManager.default.removeItem(at: file)
      throw error
    }
  }

  private func warmSilentPlayback(
    _ file: URL,
    timeout: TimeInterval = 20,
    makeCore: () -> MpvAudioPlayerCore = { MpvAudioPlayerCore() }
  ) throws -> MpvAudioPlayerCore? {
    for attempt in 1...2 {
      let core = makeCore()
      var warmed = false
      defer {
        if !warmed { disposeSilentPlaybackCore(core) }
      }
      guard core.initialize() else {
        XCTFail("Could not initialize the silent playback fixture")
        return nil
      }
      core.command(["loadfile", file.path])
      try awaitProperty(core, name: "pause", value: "no").get()
      do {
        warmed = try waitForPlaybackPosition(positionSampling(core), atLeast: 3, timeout: timeout) != nil
        return warmed ? core : nil
      } catch let timeout as PropertyReadTimeout {
        guard attempt == 1 else { throw timeout }
        XCTContext.runActivity(named: "Silent playback warm-up retry: time-pos read timed out") { _ in }
      }
    }
    return nil
  }

  private func disposeSilentPlaybackCore(_ core: MpvAudioPlayerCore) {
    core.dispose()
    core.queue.sync {}
  }

  private func stopSilentPlayback(_ core: MpvAudioPlayerCore, file: URL) {
    disposeSilentPlaybackCore(core)
    try? FileManager.default.removeItem(at: file)
  }

  private struct PlaybackPositionSampling {
    let uptime: () -> TimeInterval
    let wait: (TimeInterval) -> Void
    let read: (TimeInterval) -> Result<String?, Error>
  }

  private func positionSampling(_ core: MpvPlayerCoreBase) -> PlaybackPositionSampling {
    PlaybackPositionSampling(
      uptime: { ProcessInfo.processInfo.systemUptime },
      wait: pump,
      read: { self.awaitGetProperty(core, name: "time-pos", timeout: $0) }
    )
  }

  private func waitForPlaybackPosition(
    _ sampling: PlaybackPositionSampling,
    atLeast target: Double,
    timeout: TimeInterval = 10
  ) throws -> Double? {
    let deadline = sampling.uptime() + timeout
    while true {
      let remaining = deadline - sampling.uptime()
      guard remaining > 0 else { return nil }
      // Simulator startup can delay a property reply. Use the playback
      // deadline for the read as well as the poll.
      let result = sampling.read(remaining)
      if case .failure(let timeout as PropertyReadTimeout) = result {
        throw timeout
      }
      if case .success(let value?) = result, let position = Double(value), position >= target {
        return position
      }
      let delay = min(0.25, deadline - sampling.uptime())
      guard delay > 0 else { return nil }
      sampling.wait(delay)
    }
  }

  private func assertPlaysAtDoubleSpeed(
    _ core: MpvPlayerCoreBase,
    after positionAfterWrite: Double,
    file: StaticString = #filePath,
    line: UInt = #line
  ) throws {
    let rate = try measurePlaybackRate(positionSampling(core), after: positionAfterWrite, file: file, line: line)
    XCTAssertEqual(rate, 2, accuracy: 0.5, "Playback rate after the speed write", file: file, line: line)
  }

  /// Wait for playback to advance after the write or resume before measuring.
  /// A three-second sample accommodates time-pos steps of up to a second at 2x.
  private func measurePlaybackRate(
    _ sampling: PlaybackPositionSampling,
    after positionAfterWrite: Double,
    file: StaticString = #filePath,
    line: UInt = #line
  ) throws -> Double {
    _ = try XCTUnwrap(
      try? waitForPlaybackPosition(sampling, atLeast: positionAfterWrite + 1),
      "Playback did not advance after the speed write",
      file: file, line: line
    )
    let windowStart = sampling.uptime()
    let windowEnd = windowStart + 3
    let sampleSlack: TimeInterval = 0.4
    let start = try XCTUnwrap(
      freshPlaybackSample(sampling, by: windowStart + sampleSlack),
      "Could not get a fresh playback position at the start of the rate window",
      file: file, line: line
    )
    // Keep a fresh backup from the last quarter-second of the same window.
    // CI can miss both reads after the endpoint even when the start read succeeds.
    let untilBackup = windowEnd - 0.25 - sampling.uptime()
    if untilBackup > 0 {
      sampling.wait(untilBackup)
    }
    let backupEnd = freshPlaybackSample(sampling, by: windowEnd)
    let untilEnd = windowEnd - sampling.uptime()
    if untilEnd > 0 {
      sampling.wait(untilEnd)
    }
    let end = try XCTUnwrap(
      freshPlaybackSample(sampling, by: windowEnd + sampleSlack) ?? backupEnd,
      "Could not get a fresh playback position at the end of the rate window",
      file: file, line: line
    )
    return (end.position - start.position) / (end.uptime - start.uptime)
  }

  private func freshPlaybackSample(
    _ sampling: PlaybackPositionSampling,
    by deadline: TimeInterval
  ) -> (position: Double, uptime: TimeInterval)? {
    while true {
      let requestedAt = sampling.uptime()
      let timeout = min(0.25, deadline - requestedAt)
      guard timeout > 0 else { return nil }
      let result = sampling.read(timeout)
      let receivedAt = sampling.uptime()
      let latency = receivedAt - requestedAt
      // mpv samples the position between request and reply. Bound the timing
      // uncertainty and use the midpoint for both samples.
      if latency <= timeout, let value = try? result.get(), let position = Double(value) {
        return (position, requestedAt + latency / 2)
      }
      let delay = min(0.025, deadline - receivedAt)
      guard delay > 0 else { return nil }
      sampling.wait(delay)
    }
  }

  /// 48 kHz stereo 16-bit PCM silence.
  private func silentWav(seconds: Int) -> Data {
    let sampleRate = 48_000
    let blockAlign = 4
    let dataSize = seconds * sampleRate * blockAlign
    var wav = Data()
    func append<T: FixedWidthInteger>(_ value: T) {
      withUnsafeBytes(of: value.littleEndian) { wav.append(contentsOf: $0) }
    }
    wav.append(contentsOf: Array("RIFF".utf8))
    append(UInt32(36 + dataSize))
    wav.append(contentsOf: Array("WAVEfmt ".utf8))
    append(UInt32(16))
    append(UInt16(1))
    append(UInt16(2))
    append(UInt32(sampleRate))
    append(UInt32(sampleRate * blockAlign))
    append(UInt16(blockAlign))
    append(UInt16(16))
    wav.append(contentsOf: Array("data".utf8))
    append(UInt32(dataSize))
    wav.append(Data(count: dataSize))
    return wav
  }

  private func pump(_ seconds: TimeInterval) {
    let elapsed = expectation(description: "\(seconds) s elapsed")
    DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { elapsed.fulfill() }
    wait(for: [elapsed], timeout: seconds + 2)
  }

  private func timePos(_ core: MpvPlayerCoreBase) throws -> Double {
    try XCTUnwrap(Double(try awaitGetProperty(core, name: "time-pos").get() ?? ""))
  }

  private func awaitProperty(
    _ core: MpvPlayerCoreBase,
    name: String,
    value: String
  ) -> Result<Void, Error> {
    let completion = expectation(description: "set \(name)")
    var propertyResult: Result<Void, Error>?
    core.setPropertyAsync(name, value: value) {
      propertyResult = $0
      completion.fulfill()
    }
    wait(for: [completion], timeout: 2)
    return propertyResult ?? .failure(failure)
  }

  private struct PropertyReadTimeout: LocalizedError {
    let name: String
    var errorDescription: String? { "Timed out getting mpv property \(name)" }
  }

  private func awaitGetProperty(
    _ core: MpvPlayerCoreBase,
    name: String,
    timeout: TimeInterval = 2
  ) -> Result<String?, Error> {
    let completion = XCTestExpectation(description: "get \(name)")
    var propertyResult: Result<String?, Error>?
    core.getPropertyAsync(name) {
      propertyResult = $0
      completion.fulfill()
    }
    switch XCTWaiter.wait(for: [completion], timeout: timeout) {
    case .completed: return propertyResult ?? .failure(failure)
    case .timedOut: return .failure(PropertyReadTimeout(name: name))
    default: return .failure(failure)
    }
  }

  private func XCTAssertSuccess(
    _ result: Result<Void, Error>,
    file: StaticString = #filePath,
    line: UInt = #line
  ) {
    if case .failure(let error) = result {
      XCTFail("Expected success, received \(error)", file: file, line: line)
    }
  }

  private func XCTAssertFailure(
    _ result: Result<Void, Error>,
    file: StaticString = #filePath,
    line: UInt = #line
  ) {
    if case .success = result {
      XCTFail("Expected failure", file: file, line: line)
    }
  }
}

#if compiler(>=6.4)
  /// Built with the iOS 27 SDK, the app gets its video-only external-display
  /// scene only for a registered scene accessory; iOS mirrors the device
  /// without one (#2471).
  final class ExternalDisplayAccessoryTests: XCTestCase {
    @MainActor
    func testRootViewControllerRegistersExternalDisplayAccessory() throws {
      guard #available(iOS 27.0, *) else { throw XCTSkip("Scene accessories need iOS 27") }

      let controller = try XCTUnwrap(
        UIApplication.shared.connectedScenes
          .compactMap { $0 as? UIWindowScene }
          .filter { !ExternalDisplayManager.isExternalDisplayRole($0.session.role) }
          .flatMap(\.windows)
          .lazy.compactMap { $0.rootViewController as? PlezyFlutterViewController }
          .first)
      let registration = try XCTUnwrap(controller.externalDisplayAccessory as? UISceneAccessoryRegistration)
      XCTAssertTrue(registration.isEnabled)
    }

    @MainActor
    func testExternalDisplayAccessoryConfigurationUsesExternalDisplaySceneDelegate() throws {
      guard #available(iOS 27.0, *) else { throw XCTSkip("Scene accessories need iOS 27") }

      let configuration = ExternalDisplayManager.makeSceneAccessoryConfiguration()
      XCTAssertEqual(configuration.name, "external-display")
      XCTAssertEqual(configuration.role, .windowExternalDisplayNonInteractive)
      XCTAssertTrue(configuration.sceneClass == UIWindowScene.self)
      XCTAssertTrue(configuration.delegateClass == ExternalDisplaySceneDelegate.self)
    }
  }
#endif

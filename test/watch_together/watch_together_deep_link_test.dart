import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:plezy/i18n/strings.g.dart';
import 'package:plezy/profiles/profile.dart';
import 'package:plezy/services/deep_links/deep_link_launcher.dart';
import 'package:plezy/services/deep_links/deep_link_service.dart';
import 'package:plezy/utils/snackbar_helper.dart';
import 'package:plezy/watch_together/providers/watch_together_provider.dart';

import '../test_helpers/watch_room_harness.dart';

class _ProfileHost implements DeepLinkProfileHost {
  @override
  List<Profile> get profiles => const [];

  @override
  String? get activeProfileId => null;

  @override
  Future<bool> switchTo(Profile profile) async => false;
}

const _channel = MethodChannel('test/watch_together_deep_link');
const _invite = 'plezy://watch-together?code=K7M-Q2X';

void _inviteTest(
  String description,
  Future<void> Function(WidgetTester tester, WatchRoomHarness world, DeepLinkService links) run, {
  String? initialLink,
}) {
  testWidgets(description, (tester) async {
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(_channel, (call) async => call.method == 'getInitialLink' ? initialLink : null);
    final links = DeepLinkService.forTesting(_channel)..host = _ProfileHost();
    final world = WatchRoomHarness(tester);
    try {
      await run(tester, world, links);
    } finally {
      _channel.setMethodCallHandler(null);
      messenger.setMockMethodCallHandler(_channel, null);
      await tester.pumpWidget(const SizedBox.shrink());
      await world.close();
    }
  });
}

Future<void> _openApp(WidgetTester tester, WatchTogetherProvider provider, DeepLinkService links) async {
  late BuildContext sessionContext;
  await tester.pumpWidget(
    watchTestApp(
      provider,
      builder: (_, child) => ScaffoldMessenger(key: rootScaffoldMessengerKey, child: child!),
      home: Builder(
        builder: (context) {
          sessionContext = context;
          return const Scaffold();
        },
      ),
    ),
  );
  links.attach(
    DeepLinkSession(profileId: null, launch: (link) => launchDeepLink(sessionContext, link, isOffline: false)),
  );
}

Future<void> _openLink(WidgetTester tester, String url) async {
  await tester.binding.defaultBinaryMessenger.handlePlatformMessage(
    _channel.name,
    const StandardMethodCodec().encodeMethodCall(MethodCall('onLink', {'url': url})),
    (_) {},
  );
}

void main() {
  _inviteTest('an invite that launches Plezy joins the room once the app is ready', (tester, world, links) async {
    final host = world.host();
    final guest = world.guest();
    await world.settle(host.createRoom());
    await links.fetchInitialLink();

    await _openApp(tester, guest, links);

    await world.until(() => guest.roomCode == host.roomCode, 'the guest joins the invited room');
  }, initialLink: _invite);

  _inviteTest('an invite received while Plezy is open joins the room immediately', (tester, world, links) async {
    final host = world.host();
    final guest = world.guest();
    await world.settle(host.createRoom());
    await _openApp(tester, guest, links);

    await _openLink(tester, _invite);

    await world.until(() => guest.roomCode == host.roomCode, 'the guest joins the invited room');
  });

  _inviteTest('opening an invite to the current room keeps the existing membership', (tester, world, links) async {
    final host = world.host();
    final guest = world.guest();
    await world.together(host, [guest]);
    final peerId = host.myPeerId;
    await _openApp(tester, host, links);

    await _openLink(tester, _invite);
    await settleWatchFrames(tester);

    expect(host.myPeerId, peerId);
    expect(host.isHost, isTrue);
  });

  _inviteTest('an invite to a missing room shows the translated error without creating a room', (
    tester,
    world,
    links,
  ) async {
    final previousLocale = LocaleSettings.currentLocale;
    await tester.runAsync(() => LocaleSettings.setLocale(AppLocale.de));
    addTearDown(() => LocaleSettings.setLocaleSync(previousLocale));
    final guest = world.guest();
    await _openApp(tester, guest, links);

    await _openLink(tester, 'plezy://watch-together?code=ABC-DEF&create=true');
    await settleWatchFrames(tester);

    expect(find.text(t.watchTogether.errors.roomNotFound), findsOneWidget);
    expect(guest.roomCode, isNull);
  });
}

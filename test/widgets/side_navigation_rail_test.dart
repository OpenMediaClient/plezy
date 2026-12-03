import 'dart:async';
import 'dart:io' show Platform;
import 'dart:ui' show PointerDeviceKind;
import 'package:plezy/media/ids.dart';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_symbols_icons/symbols.dart';
import 'package:plezy/focus/input_mode_tracker.dart';
import 'package:plezy/i18n/strings.g.dart';
import 'package:plezy/media/media_backend.dart';
import 'package:plezy/media/media_kind.dart';
import 'package:plezy/media/media_library.dart';
import 'package:plezy/media/media_server_client.dart';
import 'package:plezy/media/server_capabilities.dart';
import 'package:plezy/navigation/navigation_tabs.dart';
import 'package:plezy/providers/catalog_sources_provider.dart';
import 'package:plezy/providers/hidden_libraries_provider.dart';
import 'package:plezy/providers/libraries_provider.dart';
import 'package:plezy/providers/multi_server_provider.dart';
import 'package:plezy/services/multi_server_manager.dart';
import 'package:plezy/services/settings_service.dart';
import 'package:plezy/theme/mono_tokens.dart';
import 'package:plezy/utils/platform_detector.dart';
import 'package:plezy/watch_together/providers/watch_together_provider.dart';
import 'package:plezy/widgets/app_icon.dart';
import 'package:plezy/widgets/side_navigation_rail.dart';
import 'package:provider/provider.dart';

import '../test_helpers/multi_server_fixtures.dart';
import '../test_helpers/prefs.dart';
import '../test_helpers/theme.dart';

/// A server whose library fetch waits on [libraries], holding the provider in
/// its loading state (the rail then swaps the library rows for a spinner).
class _GatedLibrariesClient implements MediaServerClient {
  final libraries = Completer<List<MediaLibrary>>();

  @override
  ServerId get serverId => ServerId('server-a');

  @override
  String get serverName => 'Server A';

  @override
  MediaBackend get backend => MediaBackend.plex;

  @override
  ServerCapabilities get capabilities => ServerCapabilities.plex;

  @override
  Future<List<MediaLibrary>> fetchLibraries() => libraries.future;

  @override
  void close() {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

/// Minimal source-bearing stand-in: the rail only reads [hasAnySource].
class _FakeCatalogSourcesProvider extends CatalogSourcesProvider {
  @override
  bool get hasAnySource => true;
}

MediaLibrary _library({
  required String id,
  required String title,
  required ServerId serverId,
  required String serverName,
  MediaKind kind = MediaKind.movie,
}) {
  return MediaLibrary(
    id: id,
    backend: MediaBackend.plex,
    title: title,
    kind: kind,
    serverId: serverId,
    serverName: serverName,
  );
}

Future<void> _press(WidgetTester tester, LogicalKeyboardKey key) async {
  await tester.sendKeyEvent(key);
  await tester.pumpAndSettle();
}

Future<void> _leaveRail(WidgetTester tester, TestGesture mouse, Finder rail) async {
  final bounds = tester.getRect(rail);
  await mouse.moveTo(Offset(bounds.right + bounds.width, bounds.center.dy));
  await tester.pump(SideNavigationRailState.hoverCollapseDelay);
  await tester.pumpAndSettle();
}

BoxDecoration? _railItemDecoration(WidgetTester tester, Finder item) {
  return tester.widget<Container>(find.descendant(of: item, matching: find.byType(Container)).first).decoration
      as BoxDecoration?;
}

AnimatedOpacity _railSurfaceOpacity(WidgetTester tester) {
  return tester
      .widgetList<AnimatedOpacity>(
        find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedOpacity)),
      )
      .singleWhere((widget) => widget.child is AnimatedContainer);
}

/// The Libraries header's expand/collapse chevron, matched by the symbol that
/// only the given state renders.
Finder _librariesChevron(IconData icon) {
  return find.descendant(of: find.widgetWithText(NavigationRailItem, 'Libraries'), matching: find.byIcon(icon));
}

Future<void> _pumpBasicRail(
  WidgetTester tester, {
  GlobalKey<SideNavigationRailState>? sideNavKey,
  NavigationTabId selectedTab = NavigationTabId.discover,
  String? selectedLibraryKey,
  List<MediaLibrary> libraries = const [],
  bool isSidebarFocused = false,
  bool alwaysExpanded = false,
  double? height,
  CatalogSourcesProvider? catalogSources,
  WatchTogetherProvider? watchTogether,
  ValueChanged<bool>? onFloatingPanelChanged,
}) async {
  await SettingsService.getInstance();

  final librariesProvider = LibrariesProvider();
  if (libraries.isNotEmpty) {
    await librariesProvider.updateLibraryOrder(libraries);
  }
  addTearDown(librariesProvider.dispose);

  final hiddenLibrariesProvider = HiddenLibrariesProvider();
  await hiddenLibrariesProvider.ensureInitialized();
  addTearDown(hiddenLibrariesProvider.dispose);

  final manager = MultiServerManager();
  final multiServerProvider = testMultiServerProvider(manager);
  addTearDown(multiServerProvider.dispose);

  final rail = SideNavigationRail(
    key: sideNavKey,
    selectedTab: selectedTab,
    selectedLibraryKey: selectedLibraryKey,
    isSidebarFocused: isSidebarFocused,
    alwaysExpanded: alwaysExpanded,
    onDestinationSelected: (_) {},
    onLibrarySelected: (_) {},
    onFloatingPanelChanged: onFloatingPanelChanged,
  );

  await tester.pumpWidget(
    TranslationProvider(
      child: MultiProvider(
        providers: [
          ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
          ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
          ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          if (catalogSources != null) ChangeNotifierProvider<CatalogSourcesProvider>.value(value: catalogSources),
          if (watchTogether != null) ChangeNotifierProvider<WatchTogetherProvider>.value(value: watchTogether),
        ],
        child: MaterialApp(
          theme: ThemeData(extensions: const [testMonoTokens]),
          home: Scaffold(
            body: height == null ? rail : SizedBox(height: height, child: rail),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    resetSharedPreferencesForTest();
    SettingsService.resetForTesting();
    TvDetectionService.debugSetAppleTVOverride(null);
    TvDetectionService.setForceTVSync(false);
    LocaleSettings.setLocaleSync(AppLocale.en);
  });

  testWidgets('closed TV rail is slim and keeps primary icons centered', (tester) async {
    TvDetectionService.debugSetAppleTVOverride(true);
    addTearDown(() => TvDetectionService.debugSetAppleTVOverride(null));
    await SettingsService.getInstance();

    final librariesProvider = LibrariesProvider();
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    addTearDown(hiddenLibrariesProvider.dispose);

    final manager = MultiServerManager();
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: MaterialApp(
            theme: ThemeData(extensions: const [testMonoTokens]),
            home: Scaffold(
              body: SideNavigationRail(
                selectedTab: NavigationTabId.discover,
                isSidebarFocused: false,
                alwaysExpanded: false,
                onDestinationSelected: (_) {},
                onLibrarySelected: (_) {},
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    expect(tester.getSize(rail).width, SideNavigationRailState.tvCollapsedWidth);

    final firstIconCenter = tester.getCenter(find.byType(AppIcon).first).dx;
    expect(firstIconCenter - tester.getTopLeft(rail).dx, closeTo(SideNavigationRailState.tvCollapsedWidth / 2, 0.1));

    final selectedItem = find.byType(NavigationRailItem).first;
    final selectedItemContainer = tester.widget<Container>(
      find.descendant(of: selectedItem, matching: find.byType(Container)).first,
    );
    // The per-item morph used to stack two `Opacity` subtrees, which cost a
    // saveLayer each on every frame of the 250 ms expand. It now crossfades via
    // colour alpha on the leaf, so a hidden indicator is a fully transparent
    // colour rather than an absent one. Either way it must be invisible.
    final indicatorColor = (selectedItemContainer.decoration as BoxDecoration?)?.color;
    expect(indicatorColor?.a ?? 0.0, 0.0);

    expect(_railSurfaceOpacity(tester).opacity, 0.0);
  });

  testWidgets('closed non-TV rail keeps an opaque surface', (tester) async {
    await _pumpBasicRail(tester);

    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    expect(tester.getSize(rail).width, SideNavigationRailState.collapsedWidth);
    expect(_railSurfaceOpacity(tester).opacity, 1.0);
  });

  testWidgets('closed desktop rail shows icon-only pill destinations', (tester) async {
    await _pumpBasicRail(tester);

    // Collapsed destinations are icon-only; labels appear only expanded.
    expect(find.text('Home'), findsNothing);

    final homeItem = find.byType(NavigationRailItem).first;
    final pillFinder = find.descendant(of: homeItem, matching: find.byType(Container)).first;
    expect(
      tester.getSize(pillFinder),
      const Size(NavigationRailItem.collapsedIndicatorWidth, NavigationRailItem.collapsedIndicatorHeight),
    );
    // Home is the selected tab: the pill carries the active indicator tint.
    expect(_railItemDecoration(tester, homeItem)?.color, testMonoTokens.text.withValues(alpha: 0.1));

    // Pill (and its icon) are centered in the rail.
    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    expect(
      tester.getCenter(pillFinder).dx - tester.getTopLeft(rail).dx,
      closeTo(SideNavigationRailState.collapsedWidth / 2, 0.1),
    );
  });

  testWidgets('expanded rail destination uses a full-width stadium indicator', (tester) async {
    await _pumpBasicRail(tester, alwaysExpanded: true);

    final homeItem = find.byType(NavigationRailItem).first;
    final indicator = find.descendant(of: homeItem, matching: find.byType(Container)).first;
    expect(tester.getSize(indicator), const Size(SideNavigationRailState.expandedWidth - 24, 48));
    expect(_railItemDecoration(tester, homeItem)?.borderRadius, BorderRadius.circular(MonoTokens.radiusFull));
  });

  testWidgets('library categories are indented under their server headings', (tester) async {
    final movies = _library(id: 'movies', title: 'Movies', serverId: ServerId('server-a'), serverName: 'Server A');
    final shows = _library(id: 'shows', title: 'Shows', serverId: ServerId('server-b'), serverName: 'Server B');
    await _pumpBasicRail(tester, alwaysExpanded: true, libraries: [movies, shows]);

    final librariesLeft = tester.getTopLeft(find.text(t.navigation.libraries)).dx;
    for (final library in [movies, shows]) {
      final serverLeft = tester.getTopLeft(find.text(library.serverName!)).dx;
      final categoryLeft = tester.getTopLeft(find.text(library.title)).dx;
      expect(serverLeft, greaterThan(librariesLeft));
      expect(categoryLeft, greaterThan(serverLeft));
    }
  });

  testWidgets('main destinations, servers, and categories have progressively smaller text and icons', (tester) async {
    final movies = _library(id: 'movies', title: 'Movies', serverId: ServerId('server-a'), serverName: 'Server A');
    final shows = _library(
      id: 'shows',
      title: 'Shows',
      serverId: ServerId('server-b'),
      serverName: 'Server B',
      kind: MediaKind.show,
    );
    await _pumpBasicRail(tester, alwaysExpanded: true, libraries: [movies, shows]);

    double labelHeight(String label) => tester.getSize(find.text(label)).height;
    final homeTextHeight = labelHeight(t.common.home);
    final serverTextHeight = labelHeight(movies.serverName!);
    expect(labelHeight(t.navigation.libraries), homeTextHeight);
    expect(serverTextHeight, lessThan(homeTextHeight));
    expect(labelHeight(movies.title), lessThan(serverTextHeight));

    final homeIconHeight = tester.getSize(find.byIcon(Symbols.home_rounded)).height;
    final serverIconHeight = tester.getSize(find.byIcon(Symbols.dns_rounded).first).height;
    expect(tester.getSize(find.byIcon(Symbols.video_library_rounded)).height, homeIconHeight);
    expect(serverIconHeight, lessThan(homeIconHeight));
    expect(tester.getSize(find.byIcon(Symbols.movie_rounded)).height, lessThan(serverIconHeight));
  });

  testWidgets('expanded TV rail keeps a transparent surface', (tester) async {
    TvDetectionService.debugSetAppleTVOverride(true);
    addTearDown(() => TvDetectionService.debugSetAppleTVOverride(null));
    await SettingsService.getInstance();

    final librariesProvider = LibrariesProvider();
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    addTearDown(hiddenLibrariesProvider.dispose);

    final manager = MultiServerManager();
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: MaterialApp(
            theme: ThemeData(extensions: const [testMonoTokens]),
            home: Scaffold(
              body: SideNavigationRail(
                selectedTab: NavigationTabId.discover,
                isSidebarFocused: true,
                alwaysExpanded: false,
                onDestinationSelected: (_) {},
                onLibrarySelected: (_) {},
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    expect(tester.getSize(rail).width, SideNavigationRailState.expandedWidth);

    expect(_railSurfaceOpacity(tester).opacity, 0.0);
  });

  testWidgets('expanded rail keeps selected background outside sidebar keyboard focus', (tester) async {
    await _pumpBasicRail(tester, alwaysExpanded: true);

    final selectedItem = find.byType(NavigationRailItem).first;
    expect(_railItemDecoration(tester, selectedItem)?.color, testMonoTokens.text.withValues(alpha: 0.1));
  });

  testWidgets('D-pad sidebar focus hides selected item background after focus moves', (tester) async {
    final sideNavKey = GlobalKey<SideNavigationRailState>();
    await _pumpBasicRail(tester, sideNavKey: sideNavKey, isSidebarFocused: true, alwaysExpanded: true);

    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();
    await _press(tester, LogicalKeyboardKey.arrowDown);

    final selectedItem = find.byType(NavigationRailItem).first;
    expect(_railItemDecoration(tester, selectedItem)?.color, isNull);
  });

  testWidgets('focusActiveItem focuses selected library and scrolls it into view', (tester) async {
    final sideNavKey = GlobalKey<SideNavigationRailState>();
    final libraries = List.generate(
      18,
      (index) => _library(id: '$index', title: 'Library $index', serverId: ServerId('server'), serverName: 'Server'),
    );
    final targetLibrary = libraries.last;

    await _pumpBasicRail(
      tester,
      sideNavKey: sideNavKey,
      selectedTab: NavigationTabId.libraries,
      selectedLibraryKey: targetLibrary.globalKey,
      libraries: libraries,
      isSidebarFocused: true,
      alwaysExpanded: true,
      height: 260,
    );

    final scrollable = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(Scrollable)).first;
    final scrollableState = tester.state<ScrollableState>(scrollable);
    expect(scrollableState.position.pixels, 0);

    sideNavKey.currentState!.focusActiveItem();
    await tester.pump();
    await tester.pumpAndSettle();

    final targetItemFinder = find.widgetWithText(NavigationRailItem, targetLibrary.title);
    expect(targetItemFinder, findsOneWidget);
    final targetItem = tester.widget<NavigationRailItem>(targetItemFinder);
    expect(targetItem.focusNode.hasFocus, isTrue);
    expect(scrollableState.position.pixels, greaterThan(0));

    final railRect = tester.getRect(find.byType(SideNavigationRail));
    final targetRect = tester.getRect(find.text(targetLibrary.title));
    expect(targetRect.top, greaterThanOrEqualTo(railRect.top));
    expect(targetRect.bottom, lessThanOrEqualTo(railRect.bottom));
  });

  testWidgets('focusActiveItem skips a remembered library row that has unmounted', (tester) async {
    await SettingsService.getInstance();
    final movies = _library(id: '1', title: 'Movies', serverId: ServerId('server-a'), serverName: 'Server A');

    final librariesProvider = LibrariesProvider();
    await librariesProvider.updateLibraryOrder([movies]);
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    addTearDown(hiddenLibrariesProvider.dispose);

    final client = _GatedLibrariesClient();
    final manager = MultiServerManager()..debugRegisterClientForTesting(client);
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    final sideNavKey = GlobalKey<SideNavigationRailState>();
    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: MaterialApp(
            theme: ThemeData(extensions: const [testMonoTokens]),
            home: Scaffold(
              body: SideNavigationRail(
                key: sideNavKey,
                selectedTab: NavigationTabId.libraries,
                selectedLibraryKey: movies.globalKey,
                isSidebarFocused: true,
                alwaysExpanded: true,
                onDestinationSelected: (_) {},
                onLibrarySelected: (_) {},
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();
    expect(
      tester.widget<NavigationRailItem>(find.widgetWithText(NavigationRailItem, 'Movies')).focusNode.hasFocus,
      isTrue,
    );
    FocusManager.instance.primaryFocus!.unfocus();
    await tester.pump();

    // A reload swaps the rows for a spinner; the remembered row's node keeps
    // its old context, so a null-context check still takes it for mounted.
    librariesProvider.initialize(multiServerProvider.aggregationService);
    unawaited(librariesProvider.loadLibraries());
    await tester.pump();
    expect(find.widgetWithText(NavigationRailItem, 'Movies'), findsNothing);

    sideNavKey.currentState!.focusActiveItem();
    await tester.pump();

    expect(
      tester.widget<NavigationRailItem>(find.widgetWithText(NavigationRailItem, 'Libraries')).focusNode.hasFocus,
      isTrue,
    );

    client.libraries.complete([movies]);
    await tester.pumpAndSettle();
  });

  testWidgets('Explore item follows the showExploreTab appearance setting', (tester) async {
    final catalogSources = _FakeCatalogSourcesProvider();
    addTearDown(catalogSources.dispose);

    await _pumpBasicRail(tester, alwaysExpanded: true, catalogSources: catalogSources);
    expect(find.widgetWithText(NavigationRailItem, 'Explore'), findsOneWidget);

    await SettingsService.instance.write(SettingsService.showExploreTab, false);
    await tester.pumpAndSettle();
    expect(find.widgetWithText(NavigationRailItem, 'Explore'), findsNothing);

    await SettingsService.instance.write(SettingsService.showExploreTab, true);
    await tester.pumpAndSettle();
    expect(find.widgetWithText(NavigationRailItem, 'Explore'), findsOneWidget);
  });

  testWidgets('collapsing the Libraries section survives a fresh rail', (tester) async {
    final movies = _library(id: '1', title: 'Movies', serverId: ServerId('server-a'), serverName: 'Server A');

    await _pumpBasicRail(tester, alwaysExpanded: true, libraries: [movies]);
    expect(_librariesChevron(Symbols.expand_less_rounded), findsOneWidget);

    await tester.tap(find.widgetWithText(NavigationRailItem, 'Libraries'));
    await tester.pumpAndSettle();
    expect(_librariesChevron(Symbols.expand_more_rounded), findsOneWidget);
    expect(SettingsService.instance.read(SettingsService.librariesSectionExpanded), isFalse);

    // Tear the rail down so the next pump builds a brand-new State — the app
    // restart the session-only flag used to lose (#1896).
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();

    await _pumpBasicRail(tester, alwaysExpanded: true, libraries: [movies]);
    expect(_librariesChevron(Symbols.expand_more_rounded), findsOneWidget);
  });

  testWidgets('a collapsed Libraries section keeps its rows out of D-pad order', (tester) async {
    await SettingsService.getInstance();
    await SettingsService.instance.write(SettingsService.librariesSectionExpanded, false);

    final movies = _library(id: '1', title: 'Movies', serverId: ServerId('server-a'), serverName: 'Server A');

    final librariesProvider = LibrariesProvider();
    await librariesProvider.updateLibraryOrder([movies]);
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    addTearDown(hiddenLibrariesProvider.dispose);

    final manager = MultiServerManager();
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    final sideNavKey = GlobalKey<SideNavigationRailState>();
    NavigationTabId? selectedTab;

    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: MaterialApp(
            theme: ThemeData(extensions: const [testMonoTokens]),
            home: Scaffold(
              body: SideNavigationRail(
                key: sideNavKey,
                selectedTab: NavigationTabId.discover,
                isSidebarFocused: true,
                alwaysExpanded: true,
                onDestinationSelected: (tab) => selectedTab = tab,
                onLibrarySelected: (_) {},
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();

    // Home -> Libraries -> Search. The Movies row is skipped while collapsed.
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.enter);

    expect(selectedTab, NavigationTabId.search);
  });

  testWidgets('collapsed rail with expanded Libraries skips focus-excluded library rows', (tester) async {
    // The library rows render under ExcludeFocus while the rail is collapsed
    // even though the Libraries section pref is expanded; targeting one used
    // to swallow DOWN forever, cutting off everything below the header.
    await SettingsService.getInstance();
    await SettingsService.instance.write(SettingsService.librariesSectionExpanded, true);

    final movies = _library(id: '1', title: 'Movies', serverId: ServerId('server-a'), serverName: 'Server A');

    final librariesProvider = LibrariesProvider();
    await librariesProvider.updateLibraryOrder([movies]);
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    addTearDown(hiddenLibrariesProvider.dispose);

    final manager = MultiServerManager();
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    final sideNavKey = GlobalKey<SideNavigationRailState>();
    NavigationTabId? selectedTab;

    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: InputModeTracker(
            child: MaterialApp(
              theme: ThemeData(extensions: const [testMonoTokens]),
              home: Scaffold(
                body: SideNavigationRail(
                  key: sideNavKey,
                  selectedTab: NavigationTabId.discover,
                  isSidebarFocused: false,
                  alwaysExpanded: false,
                  onDestinationSelected: (tab) => selectedTab = tab,
                  onLibrarySelected: (_) {},
                ),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();

    // Home -> Libraries -> Search. The Movies row stays out of D-pad order
    // while the rail is collapsed, so DOWN lands on the next real row.
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.enter);

    expect(selectedTab, NavigationTabId.search);
  });

  testWidgets('hover expands the rail as an overlay and collapses on exit', (tester) async {
    await SettingsService.getInstance();

    final librariesProvider = LibrariesProvider();
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    addTearDown(hiddenLibrariesProvider.dispose);

    final manager = MultiServerManager();
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    final scrimReports = <bool>[];

    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: MaterialApp(
            theme: ThemeData(extensions: const [testMonoTokens]),
            home: Scaffold(
              body: SideNavigationRail(
                selectedTab: NavigationTabId.discover,
                isSidebarFocused: false,
                alwaysExpanded: false,
                onDestinationSelected: (_) {},
                onFloatingPanelChanged: scrimReports.add,
                onLibrarySelected: (_) {},
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final rail = find.byType(SideNavigationRail);
    final collapsedWidth = tester.getSize(rail).width;
    expect(collapsedWidth, SideNavigationRailState.collapsedWidth);

    final gesture = await tester.createGesture(kind: PointerDeviceKind.mouse);
    addTearDown(gesture.removePointer);
    await gesture.addPointer(location: const Offset(799, 599));
    await tester.pump();
    await gesture.moveTo(tester.getCenter(rail));
    await tester.pumpAndSettle();

    // The floating overlay casts a shadow and the shell scrims the content.
    final surface = _railSurfaceOpacity(tester).child! as AnimatedContainer;
    final surfaceDecoration = surface.decoration! as BoxDecoration;
    expect(surfaceDecoration.boxShadow, isNotEmpty);
    expect(scrimReports.last, isTrue);

    expect(tester.getSize(rail).width, allOf(SideNavigationRailState.expandedWidth, greaterThan(collapsedWidth)));

    await _leaveRail(tester, gesture, rail);

    expect(tester.getSize(rail).width, collapsedWidth);
    expect(scrimReports.last, isFalse);
  });

  testWidgets('tapping the rail expands it and tapping outside restores the collapsed width', (tester) async {
    await _pumpBasicRail(tester);
    final rail = find.byType(SideNavigationRail);
    final collapsedWidth = tester.getSize(rail).width;
    expect(collapsedWidth, SideNavigationRailState.collapsedWidth);

    await tester.tap(rail, kind: PointerDeviceKind.touch);
    await tester.pumpAndSettle();
    expect(tester.getSize(rail).width, SideNavigationRailState.expandedWidth);

    final scaffold = tester.getRect(find.byType(Scaffold));
    final outside = Offset((tester.getRect(rail).right + scaffold.right) / 2, scaffold.center.dy);
    await tester.tapAt(outside, kind: PointerDeviceKind.touch);
    await tester.pumpAndSettle();
    expect(tester.getSize(rail).width, collapsedWidth);
  });

  /// An always-open rail is docked: hovering it must not report a floating
  /// panel, or the shell scrims the app behind an already-visible sidebar.
  testWidgets('always-open rail reports no floating panel on hover', (tester) async {
    final scrimReports = <bool>[];
    await _pumpBasicRail(tester, alwaysExpanded: true, onFloatingPanelChanged: scrimReports.add);

    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    expect(tester.getSize(rail).width, SideNavigationRailState.expandedWidth);

    final gesture = await tester.createGesture(kind: PointerDeviceKind.mouse);
    addTearDown(gesture.removePointer);
    await gesture.addPointer(location: const Offset(799, 599));
    await tester.pump();
    await gesture.moveTo(tester.getCenter(rail));
    await tester.pumpAndSettle();

    expect(scrimReports, isNot(contains(true)));

    // Toggling always-open off while still hovered converts the docked rail
    // into a floating panel — the shell must be told to scrim.
    await _pumpBasicRail(tester, alwaysExpanded: false, onFloatingPanelChanged: scrimReports.add);
    expect(scrimReports.last, isTrue);

    await _leaveRail(tester, gesture, rail);
    expect(scrimReports.last, isFalse);
  });

  testWidgets('Watch Together stays above Settings in the footer and opens with Enter', (tester) async {
    final sideNavKey = GlobalKey<SideNavigationRailState>();
    final watchTogether = WatchTogetherProvider();
    addTearDown(watchTogether.dispose);
    final libraries = List.generate(
      10,
      (index) =>
          _library(id: 'movies-$index', title: 'Movies $index', serverId: ServerId('server-a'), serverName: 'Server A'),
    );
    await _pumpBasicRail(
      tester,
      sideNavKey: sideNavKey,
      selectedTab: NavigationTabId.settings,
      isSidebarFocused: true,
      alwaysExpanded: true,
      libraries: libraries,
      height: 360,
      watchTogether: watchTogether,
    );

    final rail = find.byType(SideNavigationRail);
    final watchAction = find.text(t.watchTogether.title);
    final settings = find.text(t.common.settings);
    final fullscreen = find.text(t.common.fullscreen);
    final showsFullscreen = Platform.isLinux || Platform.isWindows;
    expect(watchAction.hitTestable(), findsOneWidget);
    expect(settings.hitTestable(), findsOneWidget);
    expect(fullscreen.hitTestable(), showsFullscreen ? findsOneWidget : findsNothing);

    final watchPosition = tester.getCenter(watchAction);
    final settingsPosition = tester.getCenter(settings);
    final fullscreenPosition = showsFullscreen ? tester.getCenter(fullscreen) : null;
    expect(watchPosition.dy, greaterThan(tester.getCenter(rail).dy));
    expect(settingsPosition.dy, greaterThan(watchPosition.dy));
    if (fullscreenPosition != null) expect(fullscreenPosition.dy, greaterThan(settingsPosition.dy));

    final home = find.text(t.common.home);
    await tester.drag(find.text(t.navigation.libraries), Offset(0, -tester.getSize(rail).height / 2));
    await tester.pumpAndSettle();
    expect(home.hitTestable(), findsNothing);
    expect(watchAction.hitTestable(), findsOneWidget);
    expect(tester.getCenter(watchAction), watchPosition);
    expect(settings.hitTestable(), findsOneWidget);
    expect(tester.getCenter(settings), settingsPosition);

    Finder focusedItem() =>
        find.byElementPredicate((element) => element == FocusManager.instance.primaryFocus?.context);
    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();
    expect(find.descendant(of: focusedItem(), matching: settings), findsOneWidget);
    if (fullscreenPosition != null) {
      expect(fullscreen.hitTestable(), findsOneWidget);
      expect(tester.getCenter(fullscreen), fullscreenPosition);
      await _press(tester, LogicalKeyboardKey.arrowDown);
      expect(find.descendant(of: focusedItem(), matching: fullscreen), findsOneWidget);
      await _press(tester, LogicalKeyboardKey.arrowUp);
    }
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(find.descendant(of: focusedItem(), matching: watchAction), findsOneWidget);
    await _press(tester, LogicalKeyboardKey.enter);
    expect(find.text(t.watchTogether.createRoom), findsOneWidget);
  });

  testWidgets('Up from the pinned footer reveals Downloads and Search in order', (tester) async {
    final sideNavKey = GlobalKey<SideNavigationRailState>();
    final libraries = List.generate(
      50,
      (index) =>
          _library(id: 'movies-$index', title: 'Movies $index', serverId: ServerId('server-a'), serverName: 'Server A'),
    );
    await _pumpBasicRail(
      tester,
      sideNavKey: sideNavKey,
      selectedTab: NavigationTabId.settings,
      isSidebarFocused: true,
      libraries: libraries,
    );

    final downloads = find.text(t.navigation.downloads);
    final search = find.text(t.common.search);
    expect(downloads.hitTestable(), findsNothing);
    expect(search.hitTestable(), findsNothing);

    Finder focusedLabel(Finder label) => find.descendant(
      of: find.byElementPredicate((element) => element == FocusManager.instance.primaryFocus?.context),
      matching: label.hitTestable(),
    );

    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();
    expect(focusedLabel(find.text(t.common.settings)), findsOneWidget);
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(focusedLabel(find.text(t.watchTogether.title)), findsOneWidget);
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(focusedLabel(downloads), findsOneWidget);
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(focusedLabel(search), findsOneWidget);
  });

  testWidgets('a short window lets users scroll from Home to the footer actions', (tester) async {
    await _pumpBasicRail(tester, alwaysExpanded: true);

    final watchTogether = find.widgetWithText(NavigationRailItem, t.watchTogether.title);
    final settings = find.widgetWithText(NavigationRailItem, t.common.settings);
    final shortHeight = tester.getBottomLeft(settings).dy - tester.getTopLeft(watchTogether).dy;
    final originalSize = tester.view.physicalSize;
    addTearDown(tester.view.resetPhysicalSize);
    tester.view.physicalSize = Size(originalSize.width, shortHeight * tester.view.devicePixelRatio);
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text(t.common.home).hitTestable(), findsOneWidget);

    final rail = find.byType(SideNavigationRail);
    final scrollable = find.descendant(of: rail, matching: find.byType(Scrollable));
    final scrollStep = tester.getSize(rail).height / 2;
    for (final label in [
      t.common.search,
      t.watchTogether.title,
      t.common.settings,
      if (Platform.isLinux || Platform.isWindows) t.common.fullscreen,
    ]) {
      final visibleLabel = find.text(label).hitTestable();
      await tester.scrollUntilVisible(visibleLabel, scrollStep, scrollable: scrollable);
      expect(visibleLabel, findsOneWidget);
    }
  });

  testWidgets('clicking Watch Together in the sidebar opens the room lobby', (tester) async {
    final watchTogether = WatchTogetherProvider();
    addTearDown(watchTogether.dispose);
    await _pumpBasicRail(tester, alwaysExpanded: true, watchTogether: watchTogether);

    final action = find.text(t.watchTogether.title);
    expect(action.hitTestable(), findsOneWidget);
    expect(find.byIcon(Symbols.group_rounded).hitTestable(), findsOneWidget);
    await tester.tap(action);
    await tester.pumpAndSettle();

    expect(find.text(t.watchTogether.createRoom), findsOneWidget);
    expect(find.text(t.watchTogether.joinRoom), findsOneWidget);
  });

  /// #2079: the TV rail is transparent so the full-bleed backdrop shows
  /// through a *docked* rail, which the shell displaces content around. A
  /// hover/touch panel floats over content at the collapsed offset instead,
  /// so a transparent one leaves the menu unreadable on top of the artwork.
  testWidgets('TV hover panel paints a surface over the content it covers', (tester) async {
    await TvDetectionService.getInstance();
    TvDetectionService.setForceTVSync(true);
    expect(PlatformDetector.isTV(), isTrue);

    await _pumpBasicRail(tester);

    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    expect(tester.getSize(rail).width, SideNavigationRailState.tvCollapsedWidth);
    expect(_railSurfaceOpacity(tester).opacity, 0.0);

    final gesture = await tester.createGesture(kind: PointerDeviceKind.mouse);
    addTearDown(gesture.removePointer);
    await gesture.addPointer(location: const Offset(799, 599));
    await tester.pump();
    await gesture.moveTo(tester.getCenter(rail));
    await tester.pumpAndSettle();

    expect(tester.getSize(rail).width, SideNavigationRailState.expandedWidth);
    expect(_railSurfaceOpacity(tester).opacity, 1.0);

    await _leaveRail(tester, gesture, rail);

    expect(tester.getSize(rail).width, SideNavigationRailState.tvCollapsedWidth);
    expect(_railSurfaceOpacity(tester).opacity, 0.0);
  });

  /// The surface fade must not outrun the width morph: a shorter fade would
  /// leave a fully grown, fully transparent panel over the content part-way
  /// through the collapse — the #2079 symptom, briefly.
  testWidgets('TV panel keeps a surface for the whole collapse', (tester) async {
    await TvDetectionService.getInstance();
    TvDetectionService.setForceTVSync(true);

    await _pumpBasicRail(tester);

    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    final gesture = await tester.createGesture(kind: PointerDeviceKind.mouse);
    addTearDown(gesture.removePointer);
    await gesture.addPointer(location: const Offset(799, 599));
    await tester.pump();
    await gesture.moveTo(tester.getCenter(rail));
    await tester.pumpAndSettle();

    final surface = _railSurfaceOpacity(tester);
    expect(surface.duration, SideNavigationRailState.expandDuration);
    expect(surface.curve, SideNavigationRailState.expandCurve);
  });

  testWidgets('TV always-open rail stays transparent', (tester) async {
    await TvDetectionService.getInstance();
    TvDetectionService.setForceTVSync(true);

    await _pumpBasicRail(tester, alwaysExpanded: true);

    final rail = find.descendant(of: find.byType(SideNavigationRail), matching: find.byType(AnimatedContainer)).first;
    expect(tester.getSize(rail).width, SideNavigationRailState.expandedWidth);
    expect(_railSurfaceOpacity(tester).opacity, 0.0);
  });

  testWidgets('Apple TV D-pad focus skips hidden downloads item', (tester) async {
    TvDetectionService.debugSetAppleTVOverride(true);
    addTearDown(() => TvDetectionService.debugSetAppleTVOverride(null));
    await SettingsService.getInstance();

    final librariesProvider = LibrariesProvider();
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    addTearDown(hiddenLibrariesProvider.dispose);

    final manager = MultiServerManager();
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    final sideNavKey = GlobalKey<SideNavigationRailState>();
    NavigationTabId? selectedTab;

    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: MaterialApp(
            theme: ThemeData(extensions: const [testMonoTokens]),
            home: Scaffold(
              body: SideNavigationRail(
                key: sideNavKey,
                selectedTab: NavigationTabId.discover,
                isSidebarFocused: true,
                alwaysExpanded: true,
                onDestinationSelected: (tab) => selectedTab = tab,
                onLibrarySelected: (_) {},
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();

    // Home -> Libraries -> Search -> Watch Together -> Settings. Apple TV omits Downloads.
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.enter);

    expect(selectedTab, NavigationTabId.settings);
  });

  testWidgets('D-pad down from a hidden server header focuses that hidden server library', (tester) async {
    await SettingsService.getInstance();

    final visibleServerALibrary = _library(
      id: '1',
      title: 'Visible Server A',
      serverId: ServerId('server-a'),
      serverName: 'Server A',
    );
    final hiddenServerALibrary = _library(
      id: '2',
      title: 'Hidden Server A',
      serverId: ServerId('server-a'),
      serverName: 'Server A',
    );
    final visibleServerBLibrary = _library(
      id: '1',
      title: 'Visible Server B',
      serverId: ServerId('server-b'),
      serverName: 'Server B',
    );

    final librariesProvider = LibrariesProvider();
    await librariesProvider.updateLibraryOrder([visibleServerALibrary, hiddenServerALibrary, visibleServerBLibrary]);
    addTearDown(librariesProvider.dispose);

    final hiddenLibrariesProvider = HiddenLibrariesProvider();
    await hiddenLibrariesProvider.ensureInitialized();
    await hiddenLibrariesProvider.hideLibrary(hiddenServerALibrary.globalKey);
    addTearDown(hiddenLibrariesProvider.dispose);

    final manager = MultiServerManager();
    final multiServerProvider = testMultiServerProvider(manager);
    addTearDown(multiServerProvider.dispose);

    final sideNavKey = GlobalKey<SideNavigationRailState>();
    var selectedLibraryKey = '';

    await tester.pumpWidget(
      TranslationProvider(
        child: MultiProvider(
          providers: [
            ChangeNotifierProvider<LibrariesProvider>.value(value: librariesProvider),
            ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibrariesProvider),
            ChangeNotifierProvider<MultiServerProvider>.value(value: multiServerProvider),
          ],
          child: MaterialApp(
            theme: ThemeData(extensions: const [testMonoTokens]),
            home: Scaffold(
              body: SideNavigationRail(
                key: sideNavKey,
                selectedTab: NavigationTabId.discover,
                isSidebarFocused: true,
                alwaysExpanded: true,
                onDestinationSelected: (_) {},
                onLibrarySelected: (key) => selectedLibraryKey = key,
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    sideNavKey.currentState!.focusActiveItem();
    await tester.pumpAndSettle();

    // Home -> Libraries -> Server A header -> visible A -> Server B header -> visible B -> Hidden Libraries.
    for (var i = 0; i < 6; i++) {
      await _press(tester, LogicalKeyboardKey.arrowDown);
    }
    await _press(tester, LogicalKeyboardKey.enter);

    // Hidden Libraries -> hidden Server A header -> hidden Server A library.
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.arrowDown);
    await _press(tester, LogicalKeyboardKey.enter);

    expect(selectedLibraryKey, hiddenServerALibrary.globalKey);
  });

  testWidgets('rail item focus repaints locally without rebuilding its parent', (tester) async {
    final focusNode = FocusNode();
    addTearDown(focusNode.dispose);
    var parentBuilds = 0;

    await tester.pumpWidget(
      InputModeTracker(
        child: MaterialApp(
          theme: ThemeData(extensions: const [testMonoTokens]),
          home: Scaffold(
            body: Builder(
              builder: (context) {
                parentBuilds++;
                return NavigationRailItem(
                  icon: Symbols.home_rounded,
                  label: const Text('Home'),
                  isSelected: false,
                  onTap: () {},
                  focusNode: focusNode,
                );
              },
            ),
          ),
        ),
      ),
    );

    final item = find.byType(NavigationRailItem);
    expect(_railItemDecoration(tester, item)?.color, isNull);
    expect(parentBuilds, 1);

    await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
    await tester.pump();

    focusNode.requestFocus();
    await tester.pump();

    expect(focusNode.hasFocus, isTrue);
    expect(_railItemDecoration(tester, item)?.color, isNotNull);
    expect(parentBuilds, 1);
  });
}

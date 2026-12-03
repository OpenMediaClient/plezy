import 'dart:ui' show PointerDeviceKind;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:plezy/i18n/strings.g.dart';
import 'package:plezy/navigation/navigation_tabs.dart';
import 'package:plezy/providers/hidden_libraries_provider.dart';
import 'package:plezy/providers/libraries_provider.dart';
import 'package:plezy/providers/multi_server_provider.dart';
import 'package:plezy/providers/theme_provider.dart';
import 'package:plezy/screens/settings/appearance_settings_screen.dart';
import 'package:plezy/screens/settings/theme_settings_screen.dart';
import 'package:plezy/services/settings_service.dart' hide ThemeMode;
import 'package:plezy/services/settings_service.dart' as settings show ThemeMode;
import 'package:plezy/services/supporter/supporter_mode.dart';
import 'package:plezy/services/supporter/supporter_service.dart';
import 'package:plezy/theme/mono_theme.dart';
import 'package:plezy/widgets/side_navigation_rail.dart';
import 'package:provider/provider.dart';

import '../../test_helpers/multi_server_fixtures.dart';
import '../../test_helpers/prefs.dart';

typedef _RailPaint = ({Color topCorner, Color topSurface, Color bottomCorner, Color bottomSurface});

Future<_RailPaint> _sampleRailPaint(WidgetTester tester, Finder rail) async {
  final boundary = tester.renderObject<RenderRepaintBoundary>(rail);
  final paint = await tester.runAsync(() async {
    final image = await boundary.toImage();
    try {
      final pixels = (await image.toByteData())!;
      Color pixelAt(int x, int y) {
        final offset = (y * image.width + x) * 4;
        return Color.fromARGB(
          pixels.getUint8(offset + 3),
          pixels.getUint8(offset),
          pixels.getUint8(offset + 1),
          pixels.getUint8(offset + 2),
        );
      }

      final center = image.width ~/ 2;
      final right = image.width - 1;
      final bottom = image.height - 1;
      return (
        topCorner: pixelAt(right, 0),
        topSurface: pixelAt(center, 0),
        bottomCorner: pixelAt(right, bottom),
        bottomSurface: pixelAt(center, bottom),
      );
    } finally {
      image.dispose();
    }
  });
  return paint!;
}

void _expectSquareCorners(_RailPaint paint) {
  expect(paint.topCorner, paint.topSurface);
  expect(paint.bottomCorner, paint.bottomSurface);
}

void _expectRoundedCorners(_RailPaint paint, _RailPaint squarePaint) {
  expect(paint.topSurface, squarePaint.topSurface);
  expect(paint.bottomSurface, squarePaint.bottomSurface);
  expect(paint.topCorner.a, lessThan(paint.topSurface.a));
  expect(paint.bottomCorner.a, lessThan(paint.bottomSurface.a));
}

Future<Finder> _pumpRailBesideAppearance(WidgetTester tester, {required bool alwaysExpanded}) async {
  final supporter = SupporterService.forTesting(availability: SupporterAvailability.hidden);
  addTearDown(supporter.dispose);
  final theme = ThemeProvider(supporter: supporter);
  addTearDown(theme.dispose);
  final libraries = LibrariesProvider();
  addTearDown(libraries.dispose);
  final hiddenLibraries = (await tester.runAsync(() async {
    final provider = HiddenLibrariesProvider();
    addTearDown(provider.dispose);
    await provider.ensureInitialized();
    return provider;
  }))!;
  final servers = testMultiServer().provider;

  const railKey = ValueKey('sidebar-paint');
  await tester.pumpWidget(
    TranslationProvider(
      child: MultiProvider(
        providers: [
          ChangeNotifierProvider<ThemeProvider>.value(value: theme),
          ChangeNotifierProvider<LibrariesProvider>.value(value: libraries),
          ChangeNotifierProvider<HiddenLibrariesProvider>.value(value: hiddenLibraries),
          ChangeNotifierProvider<MultiServerProvider>.value(value: servers),
        ],
        child: MaterialApp(
          theme: monoTheme(MonoPalette.dark).copyWith(platform: TargetPlatform.linux),
          home: Scaffold(
            body: Row(
              children: [
                RepaintBoundary(
                  key: railKey,
                  child: SideNavigationRail(
                    selectedTab: NavigationTabId.discover,
                    alwaysExpanded: alwaysExpanded,
                    onDestinationSelected: (_) {},
                    onLibrarySelected: (_) {},
                  ),
                ),
                const Expanded(child: AppearanceSettingsScreen()),
              ],
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return find.byKey(railKey);
}

Future<Finder> _showRoundedCornersSwitch(WidgetTester tester) async {
  final appearance = find.byType(AppearanceSettingsScreen);
  final switchTile = find.widgetWithText(SwitchListTile, t.settings.enableSideNavRoundedCorners);
  final scrollable = find.descendant(of: appearance, matching: find.byType(Scrollable)).first;
  await tester.scrollUntilVisible(switchTile, tester.getSize(appearance).height / 2, scrollable: scrollable);
  await tester.pumpAndSettle();
  return switchTile;
}

void main() {
  setUp(() async {
    resetSharedPreferencesForTest();
    SettingsService.resetForTesting();
    await SettingsService.getInstance();
    LocaleSettings.setLocaleSync(AppLocale.en);
  });

  testWidgets('appearance screen renders every reorganized group', (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1000, 3000);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);

    final supporter = SupporterService.forTesting(availability: SupporterAvailability.hidden);
    addTearDown(supporter.dispose);
    final theme = ThemeProvider(supporter: supporter);
    addTearDown(theme.dispose);
    await tester.pumpWidget(
      ChangeNotifierProvider<ThemeProvider>.value(
        value: theme,
        child: MaterialApp(theme: monoTheme(MonoPalette.dark), home: const AppearanceSettingsScreen()),
      ),
    );
    await tester.pumpAndSettle();

    for (final group in [
      t.settings.display,
      t.settings.libraryAndCards,
      t.settings.homeScreen,
      t.settings.navigation,
    ]) {
      expect(find.text(group), findsOneWidget, reason: 'group $group missing');
    }
    final scrollable = find.byType(Scrollable).first;
    await tester.scrollUntilVisible(find.text(t.settings.liveTv), 500, scrollable: scrollable);
    expect(find.text(t.settings.liveTvDefaultFavorites), findsOneWidget);
    // Moved away: profile prompt and performance overlay no longer live here.
    expect(find.text(t.settings.requireProfileSelectionOnOpen), findsNothing);
    expect(find.text(t.settings.autoHidePerformanceOverlay), findsNothing);
  });

  testWidgets('Appearance rounds the hover sidebar corners while preserving its surface', (tester) async {
    final rail = await _pumpRailBesideAppearance(tester, alwaysExpanded: false);
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    addTearDown(mouse.removePointer);
    await mouse.addPointer(location: tester.getCenter(rail));
    await tester.pumpAndSettle();
    expect(tester.getSize(rail).width, SideNavigationRailState.expandedWidth);
    final squarePaint = await _sampleRailPaint(tester, rail);
    _expectSquareCorners(squarePaint);

    await mouse.moveTo(tester.getCenter(find.byType(AppearanceSettingsScreen)));
    await tester.pump(SideNavigationRailState.hoverCollapseDelay);
    await tester.pumpAndSettle();

    final toggle = await _showRoundedCornersSwitch(tester);
    expect(tester.widget<SwitchListTile>(toggle).value, isFalse);
    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(tester.widget<SwitchListTile>(toggle).value, isTrue);
    await mouse.moveTo(tester.getCenter(rail));
    await tester.pumpAndSettle();
    expect(tester.getSize(rail).width, SideNavigationRailState.expandedWidth);
    _expectRoundedCorners(await _sampleRailPaint(tester, rail), squarePaint);
  });

  testWidgets('Appearance rounds and squares the corners while the sidebar stays pinned open', (tester) async {
    final rail = await _pumpRailBesideAppearance(tester, alwaysExpanded: true);
    final toggle = await _showRoundedCornersSwitch(tester);
    final expandedWidth = tester.getSize(rail).width;
    expect(expandedWidth, SideNavigationRailState.expandedWidth);
    final squarePaint = await _sampleRailPaint(tester, rail);
    _expectSquareCorners(squarePaint);

    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(tester.getSize(rail).width, expandedWidth);
    _expectRoundedCorners(await _sampleRailPaint(tester, rail), squarePaint);

    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(tester.getSize(rail).width, expandedWidth);
    expect(await _sampleRailPaint(tester, rail), squarePaint);
  });

  testWidgets('the Theme entry opens the theme picker and a pick applies live', (tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1000, 3000);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);

    final supporter = SupporterService.forTesting(availability: SupporterAvailability.free);
    addTearDown(supporter.dispose);
    final theme = ThemeProvider(supporter: supporter);
    addTearDown(theme.dispose);
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider<SupporterService>.value(value: supporter),
          ChangeNotifierProvider<ThemeProvider>.value(value: theme),
        ],
        child: Consumer<ThemeProvider>(
          builder: (_, provider, _) => MaterialApp(
            theme: provider.lightTheme,
            darkTheme: provider.darkTheme,
            themeMode: provider.materialThemeMode,
            home: const AppearanceSettingsScreen(),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text(t.settings.theme));
    await tester.pumpAndSettle();
    expect(find.byType(ThemeSettingsScreen), findsOneWidget);

    await tester.tap(find.text(t.settings.plumTheme));
    await tester.pumpAndSettle();

    expect(SettingsService.instance.read(SettingsService.themeMode), settings.ThemeMode.plum);
    expect(theme.themeMode, settings.ThemeMode.plum);
    final screenTheme = Theme.of(tester.element(find.byType(ThemeSettingsScreen)));
    expect(screenTheme.scaffoldBackgroundColor, MonoPalette.plum.bg);
    expect(screenTheme.colorScheme.primary, MonoPalette.plum.accent);

    await tester.pageBack();
    await tester.pumpAndSettle();
    // Back on Appearance, the entry's subtitle names the active preset.
    expect(
      find.descendant(of: find.byType(AppearanceSettingsScreen), matching: find.text(t.settings.plumTheme)),
      findsOneWidget,
    );
  });
}

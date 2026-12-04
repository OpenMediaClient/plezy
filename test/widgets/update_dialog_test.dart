import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:plezy/i18n/strings.g.dart';
import 'package:plezy/utils/update_dialog.dart';

void main() {
  testWidgets('the update dialog includes release notes and keeps its actions available', (tester) async {
    final releaseNotes = [
      'Resume playback after switching profiles.',
      for (var item = 1; item <= 40; item++) 'Playback improvement $item.',
      'Keep watch history in sync.',
    ].join('\n');

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () => showUpdateAvailableDialog(
                context,
                {
                  'latestVersion': '3.1.0',
                  'currentVersion': '3.0.0',
                  'releaseUrl': 'https://example.com/3.1.0',
                  'releaseNotes': releaseNotes,
                },
                title: t.update.available,
                dismissLabel: t.common.close,
              ),
              child: const Text('Open update'),
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.text('Open update'));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.textContaining('Resume playback after switching profiles.'), findsOneWidget);
    expect(find.textContaining('Keep watch history in sync.'), findsOneWidget);
    final notes = find.text(releaseNotes);
    final start = tester.getTopLeft(notes).dy;
    await tester.dragFrom(tester.getCenter(find.byType(AlertDialog)), const Offset(0, -300));
    await tester.pumpAndSettle();
    expect(tester.getTopLeft(notes).dy, lessThan(start));
    expect(find.text(t.update.viewRelease).hitTestable(), findsOneWidget);

    await tester.tap(find.text(t.common.close));
    await tester.pumpAndSettle();
    expect(find.text(t.update.available), findsNothing);
  });
}

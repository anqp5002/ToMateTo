import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/features/taste/taste_models.dart';
import 'package:tomateto/features/taste/taste_repository.dart';
import 'package:tomateto/features/taste/taste_session_controller.dart';
import 'package:tomateto/features/taste/today_pick.dart';
import 'package:tomateto/repositories/content_repository.dart';

class _Gateway implements TasteGateway {
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

TasteHit pick(String key, String name, double score, {bool partial = false}) =>
    TasteHit(
      token: key,
      post: PostData({
        'id': key,
        'dishName': name,
        'images': <Object?>[],
        'restaurant': {'id': '1', 'name': 'Bếp Mộc'},
      }),
      matchScore: score,
      matchedAxes: [TasteAxis.sweet, if (!partial) TasteAxis.spicy],
      missingAxes: [if (partial) TasteAxis.spicy],
      calibratedAxes: const [],
      reasons: const [TasteReason.sessionMatch],
      evidence: partial ? TasteEvidence.limited : TasteEvidence.supported,
    );

TasteSessionController controller() =>
    TasteSessionController(gateway: _Gateway())..applyIntent(const [
      TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3),
      TasteOverride(axis: TasteAxis.sweet, target: 2, weight: 1),
    ]);

void main() {
  test('Unknown spicy level changes the range and ranking. No claims for trending, hidden or invalid hits.', () {
    final s = controller();
    addTearDown(s.dispose);
    final a = pick('1', 'Phở gà', 90);
    final b = pick('2', 'Bún bò', 100, partial: true);
    final c = pick('3', '  PHỞ  GÀ ', 65);
    final hits = [b, c, a, pick('4', 'Mì', double.nan), pick('5', 'Cơm', 105)];
    expect(mealRange(b, s), (low: 43.75, high: 100.0));
    expect(mealOptions(hits, TasteStrategy.personalized, s), [a, b]);
    expect(mealOptions(hits, TasteStrategy.trending, s), isEmpty);
    expect(mealOptions(hits, TasteStrategy.empty, s), isEmpty);
    s.markHidden('1');
    expect(mealOptions(hits, TasteStrategy.personalized, s), [c, b]);
    s.applyIntent(const [
      TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3, maximum: 1),
    ]);
    expect(mealOptions(hits, TasteStrategy.personalized, s), [c]);
  });
  for (final large in [false, true]) {
    testWidgets(
      large
          ? '320dp with 200% text, hard limit survives changes'
          : 'Open, explain and rotate without hiding',
      (tester) async {
        tester.view.devicePixelRatio = 1;
        tester.view.physicalSize = Size(large ? 320 : 390, 844);
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final s = controller();
        addTearDown(s.dispose);
        if (large) {
          s.applyIntent(const [
            TasteOverride(
              axis: TasteAxis.spicy,
              target: 1,
              weight: 3,
              maximum: 1,
            ),
          ]);
        }
        int opens = 0, rotations = 0, hides = 0;
        await tester.pumpWidget(
          MaterialApp(
            theme: buildAppTheme(),
            home: MediaQuery(
              data: MediaQueryData(
                size: tester.view.physicalSize,
                textScaler: TextScaler.linear(large ? 2 : 1),
              ),
              child: Scaffold(
                body: SingleChildScrollView(
                  padding: const EdgeInsets.all(12),
                  child: TodayPick(
                    hit: pick('1', 'Phở gà xé lá chanh', 90),
                    alternative: large
                        ? null
                        : pick('2', 'Bún bò', 100, partial: true),
                    first: true,
                    session: s,
                    resolveImageUri: Uri.parse,
                    onOpen: () => opens++,
                    onHide: () => hides++,
                    onChange: () => rotations++,
                  ),
                ),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.text('Món hợp gu hôm nay'), findsOneWidget);
        expect(find.textContaining('43,75'), findsNothing);
        final more = find.byTooltip('Vì sao chọn món này?');
        await tester.ensureVisible(more);
        await tester.pumpAndSettle();
        await tester.tap(more);
        await tester.pumpAndSettle();
        if (!large) {
          expect(find.textContaining('43,75'), findsOneWidget);
        }
        Future<void> tap(String label) async {
          final t = find.text(label);
          await tester.ensureVisible(t);
          await tester.pumpAndSettle();
          await tester.tap(t);
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
        }

        expect(find.textContaining('Điểm khớp'), findsOneWidget);
        await tap('Đóng');
        await tap('Đổi món');
        await tap('Xem món');
        expect([rotations, opens, hides], [1, 1, 0]);
        expect(
          s.intent.singleWhere((item) => item.axis == TasteAxis.spicy).maximum,
          large ? 1 : null,
        );
        expect(s.savedProfile, TasteProfile.empty);
      },
    );
  }
}

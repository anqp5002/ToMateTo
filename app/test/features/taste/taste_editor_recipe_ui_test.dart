import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/core/result/result.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/core/theme/app_tokens.dart';
import 'package:tomateto/features/taste/taste_editor_screen.dart';
import 'package:tomateto/features/taste/taste_events.dart';
import 'package:tomateto/features/taste/taste_models.dart';
import 'package:tomateto/features/taste/taste_recipe_panel.dart';
import 'package:tomateto/features/taste/taste_repository.dart';
import 'package:tomateto/features/taste/taste_session_controller.dart';

final class _UiTestTasteGateway implements TasteGateway {
  TasteProfile profile = const TasteProfile(
    revision: 3,
    preferences: <TastePreference>[
      TastePreference(axis: TasteAxis.spicy, target: 2, weight: 3),
    ],
  );

  TasteDetail detailResponse = const TasteDetail(
    token: 'td-ui-1',
    recipeVersion: 'rv-901',
    hints: <TasteHint>[
      TasteHint(
        axis: TasteAxis.spicy,
        ingredientIndex: 1,
        stepIndex: 1,
        description: 'Giảm sa tế ở bước 2 để ít cay hơn.',
      ),
    ],
    canAdjust: true,
  );

  int adjustCalls = 0;
  final List<TasteEventDraft> recordedEvents = <TasteEventDraft>[];

  @override
  Future<Result<TasteProfile>> myTasteProfile() async =>
      Result.success(profile);

  @override
  Future<Result<TasteProfile>> putTasteProfile({
    required String requestId,
    required int expectedRevision,
    required List<TastePreference> preferences,
  }) async {
    profile = TasteProfile(
      revision: expectedRevision + 1,
      preferences: preferences,
    );
    return Result.success(profile);
  }

  @override
  Future<Result<TastePage>> browse({
    required TasteSurface surface,
    required String sessionId,
    required List<TasteOverride> intent,
    String? query,
    double? latitude,
    double? longitude,
    int? radiusMeters,
    int first = 10,
    String? after,
  }) async => const Result.success(
    TastePage(
      requestId: 'req-ui',
      strategy: TasteStrategy.empty,
      policyVersion: 'H-3.1',
      usedDefaultLocation: true,
      hits: <TasteHit>[],
      hasNextPage: false,
    ),
  );

  @override
  Future<Result<TasteDetail>> detail({
    required String sessionId,
    required String postId,
    required List<TasteOverride> intent,
  }) async => Result.success(detailResponse);

  @override
  Future<Result<TasteAdjustment>> adjustRecipe({
    required String requestId,
    required String token,
    required String recipeVersion,
    required TasteAxis axis,
    int? servings,
  }) async {
    adjustCalls++;
    return Result.success(
      TasteAdjustment(
        draftId: 'drf-ui',
        recipeVersion: recipeVersion,
        axis: axis,
        stepIndex: 1,
        originalStep: 'Nêm sa tế vừa ăn',
        suggestion: 'Cho sa tế từng ít một và để riêng khi ăn.',
      ),
    );
  }

  @override
  Future<Result<bool>> discardDraft({
    required String draftId,
    required String requestId,
  }) async => const Result.success(true);

  @override
  Future<Result<List<TasteReceipt>>> recordEvents(
    List<TasteEventDraft> events,
  ) async {
    recordedEvents.addAll(events);
    return Result.success(<TasteReceipt>[
      for (final e in events) TasteReceipt(eventId: e.eventId, accepted: true),
    ]);
  }
}

void main() {
  testWidgets(
    'TasteEditorScreen: 320dp @ 200% text zero overflow, Vietnamese sans headings, progressive technical disclosure, and discard guard',
    (tester) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final gateway = _UiTestTasteGateway();
      final session = TasteSessionController(gateway: gateway);
      session.syncAccount('1');
      await session.loadSavedProfile();

      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: const TextScaler.linear(2.0)),
            child: child!,
          ),
          home: TasteEditorScreen(session: session),
        ),
      );
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);

      // Headings use Vietnamese sans (BeVietnamPro) and no trailing period.
      final titleWidget = tester.widget<Text>(find.text('Bạn thích vị nào?'));
      expect(titleWidget.style?.fontFamily, AppTokens.bodyFont);
      expect(titleWidget.data!.endsWith('.'), isFalse);

      // Technical details are collapsed by default.
      expect(find.textContaining('Phiên bản hồ sơ: rev 3'), findsNothing);
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey<String>('taste_editor_tech_toggle')),
        200,
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('taste_editor_tech_toggle')),
      );
      await tester.pumpAndSettle();
      expect(find.text('Phiên bản hồ sơ: rev 3'), findsOneWidget);
      expect(tester.takeException(), isNull);

      // Zero gradients anywhere in the tree.
      for (final container in tester.widgetList<Container>(
        find.byType(Container),
      )) {
        final dec = container.decoration;
        if (dec is BoxDecoration) {
          expect(dec.gradient, isNull);
        }
      }

      // Edit a level -> Hủy triggers discard confirmation dialog.
      await tester.drag(find.byType(ListView), const Offset(0, 1200));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(find.text('0').first, 150);
      await tester.tap(find.text('0').first);
      await tester.pumpAndSettle();

      await tester.scrollUntilVisible(find.text('Hủy'), 200);
      await tester.tap(find.text('Hủy'));
      await tester.pumpAndSettle();
      expect(find.text('Hủy thay đổi chưa lưu?'), findsOneWidget);

      await tester.tap(find.text('Ở lại'));
      await tester.pumpAndSettle();
      expect(find.text('Hủy thay đổi chưa lưu?'), findsNothing);
      expect(find.byType(TasteEditorScreen), findsOneWidget);

      session.dispose();
    },
  );

  testWidgets(
    'TasteRecipePanel: 320dp @ 200% text zero overflow, no gradients/nested bordered cards, servings limit, and collapsible technical details',
    (tester) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final gateway = _UiTestTasteGateway();
      final session = TasteSessionController(gateway: gateway);
      session.syncAccount('1');
      final tracker = TasteEventTracker(session: session);
      int? highlightedStep;

      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: const TextScaler.linear(2.0)),
            child: child!,
          ),
          home: Scaffold(
            body: SingleChildScrollView(
              padding: const EdgeInsets.all(AppTokens.space16),
              child: TasteRecipePanel(
                postId: '501',
                hasRecipe: true,
                instructions: const <String>[
                  'Chuẩn bị bún',
                  'Nêm sa tế vừa ăn',
                ],
                session: session,
                tracker: tracker,
                onHighlightStep: (idx) => highlightedStep = idx,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(gateway.adjustCalls, 0);

      // Heading uses Vietnamese sans and has no trailing period.
      final heading = tester.widget<Text>(
        find.text('Gợi ý theo khẩu vị của bạn'),
      );
      expect(heading.style?.fontFamily, AppTokens.bodyFont);
      expect(heading.data!.endsWith('.'), isFalse);

      // Tap hint highlights exact step.
      await tester.ensureVisible(find.text('Cay · Bước 2'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Cay · Bước 2'));
      await tester.pumpAndSettle();
      expect(highlightedStep, 1);

      // Invalid servings (> 100) shows error and does NOT invoke AI.
      await tester.enterText(find.byType(TextField), '150');
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Chỉnh theo khẩu vị'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Chỉnh theo khẩu vị'));
      await tester.pumpAndSettle();
      expect(gateway.adjustCalls, 0);
      expect(
        find.text('Số người ăn phải là số nguyên từ 1 đến 100'),
        findsOneWidget,
      );

      // Valid blank servings calls AI and shows draft diff cleanly without nested bordered cards or gradients.
      await tester.enterText(find.byType(TextField), '');
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Chỉnh theo khẩu vị'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Chỉnh theo khẩu vị'));
      await tester.pumpAndSettle();
      expect(gateway.adjustCalls, 1);
      expect(find.textContaining('Bước gốc: Nêm sa tế vừa ăn'), findsOneWidget);
      expect(tester.takeException(), isNull);

      int fullBorderedRoundedBoxes = 0;
      for (final container in tester.widgetList<Container>(
        find.byType(Container),
      )) {
        final dec = container.decoration;
        if (dec is BoxDecoration) {
          expect(dec.gradient, isNull);
          final border = dec.border;
          if (dec.borderRadius != null &&
              border is Border &&
              border.top.width > 0 &&
              border.right.width > 0 &&
              border.bottom.width > 0 &&
              border.left.width > 0) {
            fullBorderedRoundedBoxes++;
          }
        }
      }
      // Only the single outer surface container has a full rounded border.
      expect(fullBorderedRoundedBoxes, 1);

      // Technical details collapsed by default, reveal recipeVersion when opened.
      expect(find.text('Phiên bản công thức: rv-901'), findsNothing);
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey<String>('taste_recipe_tech_toggle')),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.ensureVisible(
        find.byKey(const ValueKey<String>('taste_recipe_tech_toggle')),
      );
      await tester.pumpAndSettle();
      await tester.tap(
        find.byKey(const ValueKey<String>('taste_recipe_tech_toggle')),
      );
      await tester.pumpAndSettle();
      expect(find.text('Phiên bản công thức: rv-901'), findsOneWidget);
      expect(tester.takeException(), isNull);

      session.dispose();
    },
  );

  testWidgets(
    'TasteRecipePanel: non-recipe post hides AI adjust and allows standalone RATE_LEVEL & MISMATCH; guest hides panel',
    (tester) async {
      final gateway = _UiTestTasteGateway()
        ..detailResponse = const TasteDetail(
          token: 'td-no-recipe',
          hints: <TasteHint>[],
          canAdjust: false,
        );
      final session = TasteSessionController(gateway: gateway);
      final tracker = TasteEventTracker(session: session);

      // Guest -> hidden
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: TasteRecipePanel(
              postId: '600',
              hasRecipe: false,
              session: session,
              tracker: tracker,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Gợi ý theo khẩu vị của bạn'), findsNothing);

      // Logged-in without recipe -> no AI button, standalone rating still works.
      session.syncAccount('1');
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: TasteRecipePanel(
                postId: '600',
                hasRecipe: false,
                session: session,
                tracker: tracker,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Chỉnh theo khẩu vị'), findsNothing);
      expect(find.byType(TextField), findsNothing);

      await tester.tap(find.text('Chưa hợp'));
      await tester.pumpAndSettle();
      expect(
        gateway.recordedEvents.any((e) => e.action == TasteAction.mismatch),
        isTrue,
      );

      expect(find.text('Gửi mức đã nếm'), findsNothing);
      await tester.tap(find.text('Chấm vị sau khi ăn'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('0').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('0').last);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Gửi mức đã nếm'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Gửi mức đã nếm'));
      await tester.pumpAndSettle();
      expect(
        gateway.recordedEvents.any(
          (e) => e.action == TasteAction.rateLevel && e.perceivedLevel == 0,
        ),
        isTrue,
      );

      session.dispose();
    },
  );
}

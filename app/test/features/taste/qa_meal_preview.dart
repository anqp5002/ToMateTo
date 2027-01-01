// Optional local Flutter rendering harness. Set MEAL_PHOTOS to a directory of
// JPGs named below and MEAL_OUTPUT to a writable directory for PNG previews.
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:tomateto/core/result/result.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/app_home.dart';
import 'package:tomateto/features/social/social_repository.dart';
import 'package:tomateto/features/taste/taste_recipe_panel.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/features/content/feed_screen.dart';
import 'package:tomateto/features/taste/taste_editor_screen.dart';
import 'package:tomateto/features/taste/taste_events.dart';
import 'package:tomateto/features/taste/taste_repository.dart';
import 'package:tomateto/features/taste/taste_models.dart';
import 'package:tomateto/features/taste/taste_session_controller.dart';
import 'package:tomateto/features/taste/meal_trail.dart';
import 'package:tomateto/repositories/content_repository.dart';

const _photos = [
  '1598103442097-8b74394b95c6',
  '1546069901-ba9599a7e63c',
  '1626645738196-c2a7c87a8f58',
];
const _names = [
  'Gà nướng da giòn',
  'Salad trứng và rau củ',
  'Cánh gà chiên giòn',
];
const _places = ['Bếp của My', 'Mộc Kitchen', 'Góc bếp An'];

class _Fixtures implements TasteGateway, ContentGateway {
  final hits = [
    for (int i = 0; i < 3; i++)
      TasteHit(
        token: 'item-$i',
        post: PostData({
          'id': '$i',
          'dishName': _names[i],
          'author': {'id': '5', 'displayName': _places[i]},
          'likeCount': 15,
          'createdAt': '2026-12-31T08:00:00Z',
          if (i != 1)
            'recipe': {
              'ingredients': ['Gà'],
            },
          if (i == 1) 'restaurant': {'name': _places[i]},
          'images': [
            {'url': _photos[i]},
          ],
        }),
        matchScore: [91.0, 94.0, 88.0][i],
        evidence: TasteEvidence.supported,
        matchedAxes: const [TasteAxis.spicy, TasteAxis.sweet],
        reasons: const [TasteReason.profileMatch],
        missingAxes: const [],
        calibratedAxes: const [],
      ),
  ];
  @override
  Future<Result<TasteDetail>> detail({
    required String sessionId,
    required String postId,
    required List<TasteOverride> intent,
  }) async => const Result.success(
    TasteDetail(
      token: 'demo-recipe',
      recipeVersion: '1',
      canAdjust: true,
      hints: [
        TasteHint(
          axis: TasteAxis.spicy,
          ingredientIndex: 1,
          stepIndex: 1,
          description:
              'Để riêng ớt lúc ướp gà, thêm khi ăn nếu bạn muốn cay hơn',
        ),
      ],
    ),
  );
  @override
  Future<Result<TasteProfile>> myTasteProfile() async => const Result.success(
    TasteProfile(
      revision: 1,
      preferences: [
        TastePreference(axis: TasteAxis.spicy, target: 1, weight: 3),
        TastePreference(axis: TasteAxis.sweet, target: 2, weight: 2),
      ],
    ),
  );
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
  }) async => Result.success(
    TastePage(
      requestId: 'demo',
      strategy: TasteStrategy.personalized,
      policyVersion: 'demo',
      usedDefaultLocation: false,
      hits: hits,
      hasNextPage: false,
    ),
  );
  @override
  Future<ContentPage> feed({String? after, String mode = 'LATEST'}) async =>
      ContentPage(hits.map((h) => h.post).toList(), null, false);
  @override
  Future<Result<List<TasteReceipt>>> recordEvents(
    List<TasteEventDraft> events,
  ) async => const Result.success([]);
  @override
  Uri imageUri(String path) => Uri.https('example.invalid', '/$path.jpg');
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw UnsupportedError(invocation.memberName.toString());
}

void main() {
  testWidgets('Render personalized feed, details and profile in Flutter', (
    t,
  ) async {
    const src = String.fromEnvironment('MEAL_PHOTOS');
    const dest = String.fromEnvironment('MEAL_OUTPUT');
    final fixtures = _Fixtures();
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = const Size(390, 844);
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    await t.runAsync(() async {
      final icons = FontLoader('MaterialIcons')
        ..addFont(rootBundle.load('fonts/MaterialIcons-Regular.otf'));
      await icons.load();
      final fonts = FontLoader('BeVietnamPro');
      for (final w in ['Regular', 'Medium', 'SemiBold', 'Bold']) {
        fonts.addFont(rootBundle.load('assets/fonts/BeVietnamPro-$w.ttf'));
      }
      await fonts.load();
      if (src.isNotEmpty) {
        for (final file in _photos) {
          final bytes = await File('$src/$file.jpg').readAsBytes();
          for (final w in [128, 1000]) {
            final provider = ResizeImage(
              NetworkImage(fixtures.imageUri(file).toString()),
              width: w,
            );
            final key = await provider.obtainKey(ImageConfiguration.empty);
            final codec = await ui.instantiateImageCodec(bytes, targetWidth: w);
            final frame = await codec.getNextFrame();
            imageCache.putIfAbsent(
              key,
              () => OneFrameImageStreamCompleter(
                Future.value(ImageInfo(image: frame.image)),
              ),
            );
            codec.dispose();
          }
        }
      }
    });
    final session = TasteSessionController(gateway: fixtures)
      ..syncAccount('an');
    addTearDown(session.dispose);
    await t.pump();
    final social = SocialRepository(
      GraphQLTransport(
        endpoint: Uri.parse('https://example.invalid/graphql'),
        session: MemorySessionStore(),
        client: MockClient(
          (_) async => throw StateError('No external requests during preview'),
        ),
      ),
    );
    final key = GlobalKey();
    Widget wrap(Widget home) => RepaintBoundary(
      key: key,
      child: MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: buildAppTheme(),
        home: home,
      ),
    );
    Future<void> snap(String name) async {
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
      if (dest.isEmpty) return;
      await t.runAsync(() async {
        final image =
            await (key.currentContext!.findRenderObject()
                    as RenderRepaintBoundary)
                .toImage(pixelRatio: 1.5);
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        File('$dest/$name.png').writeAsBytesSync(bytes!.buffer.asUint8List());
        image.dispose();
      });
    }

    await t.pumpWidget(
      wrap(
        ContentHome(
          gateway: fixtures,
          tasteSession: session,
          viewerId: 'an',
          preferTaste: true,
          actions: (post) => PostActions(
            key: ObjectKey(post),
            post: post,
            repo: social,
            login: () {},
            openAuthor: () {},
            openSaved: (_) {},
          ),
          headerActions: [
            IconButton(
              onPressed: () {},
              icon: const Icon(Icons.explore_outlined),
            ),
            IconButton(
              onPressed: () {},
              icon: const Icon(Icons.notifications_outlined),
            ),
            IconButton(
              onPressed: () {},
              icon: const Icon(Icons.account_circle_outlined),
            ),
          ],
          tasteTracker: TasteEventTracker(session: session),
          onOpenSearch: () {},
        ),
      ),
    );
    await snap('Truoc_khi_luu');
    expect(find.text('Xem món'), findsOneWidget);
    session.trail.open(fixtures.hits.last.post, MealGoal.saved);
    await t.drag(find.byType(CustomScrollView), const Offset(0, 400));
    await snap('Bang_tin');
    expect(find.text('Xem công thức'), findsOneWidget);
    expect(
      find.textContaining('cũng giòn như món bạn vừa lưu'),
      findsOneWidget,
    );
    await t.tap(find.byTooltip('Vì sao chọn món này?').first);
    await snap('Ly_do');
    await t.tap(find.text('Đóng'));
    await t.pumpAndSettle();
    await t.tap(find.text('Chọn vị'));
    await snap('Bua_nay');
    Navigator.of(t.element(find.text('Áp dụng'))).pop();
    await t.pumpAndSettle();
    await t.pumpWidget(wrap(TasteEditorScreen(session: session)));
    await snap('Khau_vi');
    await t.pumpWidget(
      wrap(
        Scaffold(
          appBar: AppBar(title: const Text('Gà nướng da giòn')),
          body: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: TasteRecipePanel(
              session: session,
              tracker: TasteEventTracker(session: session),
              postId: '0',
              hasRecipe: true,
              instructions: const [
                'Làm sạch gà',
                'Ướp gà với muối và ớt',
                'Nướng đến khi da giòn',
              ],
            ),
          ),
        ),
      ),
    );
    await snap('Cong_thuc');
    await t.tap(find.text('Chấm vị sau khi ăn'));
    await snap('Cham_vi');
    await t.pumpWidget(const SizedBox.shrink());
  });
}

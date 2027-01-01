import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/failure/app_failure.dart';
import 'package:tomateto/core/result/result.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/core/transport/transport_response.dart';
import 'package:tomateto/features/content/feed_screen.dart';
import 'package:tomateto/features/content/post_detail_screen.dart';
import 'package:tomateto/features/discovery/discovery_panels.dart';
import 'package:tomateto/features/discovery/discovery_repository.dart';
import 'package:tomateto/features/discovery/search_repository.dart';
import 'package:tomateto/features/discovery/search_screen.dart';
import 'package:tomateto/features/profile/profile_controller.dart';
import 'package:tomateto/features/profile/profile_repository.dart';
import 'package:tomateto/features/profile/profile_screen.dart';
import 'package:tomateto/features/taste/taste_controls.dart';
import 'package:tomateto/features/taste/taste_editor_screen.dart';
import 'package:tomateto/features/taste/taste_events.dart';
import 'package:tomateto/features/taste/taste_feed_controller.dart';
import 'package:tomateto/features/taste/taste_models.dart';
import 'package:tomateto/features/taste/taste_repository.dart';
import 'package:tomateto/features/taste/taste_session_controller.dart';
import 'package:tomateto/repositories/content_repository.dart';

PostData _samplePost({
  required String id,
  required String dishName,
  bool withRecipe = false,
}) => PostData(<String, Object?>{
  'id': id,
  'dishName': dishName,
  'caption': 'Nước dùng đậm đà thơm sả',
  'address': withRecipe ? '' : '12 Hàng Bông',
  'priceRange': 'FROM_50K_TO_100K',
  'createdAt': '2026-12-31T08:00:00Z',
  'author': <String, Object?>{'id': '2', 'displayName': 'Lan'},
  'images': <Object?>[],
  'likeCount': 3,
  'isLikedByViewer': false,
  'isSavedByViewer': false,
  if (!withRecipe)
    'restaurant': <String, Object?>{'id': '50', 'name': 'Bún Bò O Xuân'},
  if (withRecipe)
    'recipe': <String, Object?>{
      'ingredients': <Object?>['Bún', 'Sa tế', 'Ớt lát'],
      'instructions': <Object?>[
        'Chuẩn bị bún',
        '',
        'Nêm sa tế vừa ăn',
        'Dọn ớt riêng',
      ],
    },
});

final class _FakeContentGateway implements ContentGateway {
  _FakeContentGateway(this.postsById);

  final Map<String, PostData> postsById;
  final List<String> feedModes = <String>[];

  @override
  Future<ContentPage> feed({String? after, String mode = 'LATEST'}) async {
    feedModes.add(mode);
    return ContentPage(postsById.values.toList(), null, false);
  }

  @override
  Future<PostData> post(String id) async => postsById[id]!;

  @override
  Future<PostData> create(JsonMap input) => throw UnimplementedError();

  @override
  Future<PostData> update(String id, JsonMap input) =>
      throw UnimplementedError();

  @override
  Future<void> delete(String id) async {}

  @override
  Future<ContentPage> myPosts({String? after}) async =>
      const ContentPage(<PostData>[], null, false);

  @override
  Future<JsonMap> upload(Uint8List bytes, String name) =>
      throw UnimplementedError();

  @override
  Uri imageUri(String path) => Uri.parse('https://example.invalid$path');
}

final class _FakeTasteGateway implements TasteGateway {
  TasteProfile profile = const TasteProfile(
    revision: 1,
    preferences: <TastePreference>[
      TastePreference(axis: TasteAxis.spicy, target: 2, weight: 3),
      TastePreference(axis: TasteAxis.sweet, target: 2, weight: 1),
    ],
  );
  bool conflictNextPut = false;
  List<TasteHit> feedHits = <TasteHit>[];
  List<TasteHit> searchHits = <TasteHit>[];
  List<TasteHit> nearbyHits = <TasteHit>[];
  TasteDetail? detailResponse;
  int adjustCalls = 0;
  int? lastAdjustServings;
  int discardCalls = 0;
  int browseCalls = 0;
  AppFailure? browseError;
  bool failNextRecordEvents = false;
  List<TastePage>? scriptedFeedPages;
  List<TastePage>? scriptedSearchPages;
  final List<TasteEventDraft> recordedEvents = <TasteEventDraft>[];
  final List<List<TasteOverride>> seenIntents = <List<TasteOverride>>[];

  @override
  Future<Result<TasteProfile>> myTasteProfile() async =>
      Result.success(profile);

  @override
  Future<Result<TasteProfile>> putTasteProfile({
    required String requestId,
    required int expectedRevision,
    required List<TastePreference> preferences,
  }) async {
    if (conflictNextPut) {
      conflictNextPut = false;
      return Result<TasteProfile>.failed(
        AppFailure(FailureKind.conflict, apiCode: 'CONFLICT'),
      );
    }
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
  }) async {
    seenIntents.add(List<TasteOverride>.from(intent));
    browseCalls++;
    if (browseError case final error?) return Result.failed(error);
    if (surface == TasteSurface.feed &&
        scriptedFeedPages != null &&
        scriptedFeedPages!.isNotEmpty) {
      return Result.success(scriptedFeedPages!.removeAt(0));
    }
    if (surface == TasteSurface.search &&
        scriptedSearchPages != null &&
        scriptedSearchPages!.isNotEmpty) {
      return Result.success(scriptedSearchPages!.removeAt(0));
    }
    final list = switch (surface) {
      TasteSurface.feed => feedHits,
      TasteSurface.search => searchHits,
      TasteSurface.nearby => nearbyHits,
    };
    return Result.success(
      TastePage(
        requestId: 'req-fake',
        strategy: list.isEmpty
            ? TasteStrategy.empty
            : TasteStrategy.personalized,
        policyVersion: 'H-3.1',
        usedDefaultLocation: latitude == null || longitude == null,
        hits: list,
        hasNextPage: false,
      ),
    );
  }

  @override
  Future<Result<TasteDetail>> detail({
    required String sessionId,
    required String postId,
    required List<TasteOverride> intent,
  }) async {
    return Result.success(
      detailResponse ??
          const TasteDetail(
            token: 'td-1',
            recipeVersion: 'rv-501',
            hints: <TasteHint>[
              TasteHint(
                axis: TasteAxis.spicy,
                ingredientIndex: 1,
                stepIndex: 1,
                description: 'Giảm sa tế ở bước 2 để ít cay hơn.',
              ),
            ],
            canAdjust: true,
          ),
    );
  }

  @override
  Future<Result<TasteAdjustment>> adjustRecipe({
    required String requestId,
    required String token,
    required String recipeVersion,
    required TasteAxis axis,
    int? servings,
  }) async {
    adjustCalls++;
    lastAdjustServings = servings;
    return Result.success(
      TasteAdjustment(
        draftId: 'drf-1',
        recipeVersion: recipeVersion,
        axis: axis,
        stepIndex: 1,
        originalStep: 'Nêm sa tế vừa ăn',
        suggestion: 'Giảm sa tế khi nêm vào nồi và để riêng khi ăn.',
      ),
    );
  }

  @override
  Future<Result<bool>> discardDraft({
    required String draftId,
    required String requestId,
  }) async {
    discardCalls++;
    return const Result.success(true);
  }

  @override
  Future<Result<List<TasteReceipt>>> recordEvents(
    List<TasteEventDraft> events,
  ) async {
    if (failNextRecordEvents) {
      failNextRecordEvents = false;
      return Result<List<TasteReceipt>>.failed(
        AppFailure(FailureKind.serviceUnavailable),
      );
    }
    recordedEvents.addAll(events);
    return Result.success(<TasteReceipt>[
      for (final e in events) TasteReceipt(eventId: e.eventId, accepted: true),
    ]);
  }
}

GraphQLTransport _stubTransport() => GraphQLTransport(
  endpoint: Uri.parse('http://localhost:18080/graphql'),
  session: MemorySessionStore(),
  client: MockClient((request) async {
    final body = jsonDecode(request.body) as Map<String, Object?>;
    final query = body['query'] as String? ?? '';
    final Map<String, Object?> data;
    if (query.contains('profile(')) {
      data = <String, Object?>{
        'profile': <String, Object?>{
          'id': '1',
          'displayName': 'Lan',
          'bio': 'Mê bún bò',
          'postCount': 2,
          'followerCount': 5,
          'followingCount': 4,
          'visibleFields': <String>['displayName', 'bio'],
        },
      };
    } else if (query.contains('profilePosts')) {
      data = <String, Object?>{
        'profilePosts': <String, Object?>{
          'edges': <Object?>[],
          'pageInfo': <String, Object?>{
            'endCursor': null,
            'hasNextPage': false,
          },
        },
      };
    } else {
      data = <String, Object?>{
        'search': <String, Object?>{'edges': <Object?>[]},
        'nearbyPlaces': <String, Object?>{
          'usedDefaultLocation': true,
          'places': <Object?>[],
        },
      };
    }
    return http.Response(
      jsonEncode(<String, Object?>{'data': data}),
      200,
      headers: <String, String>{'content-type': 'application/json'},
    );
  }),
);

void main() {
  for (final filtered in [false, true]) {
    testWidgets(
      'Legacy router preserves explicit meal filters (filtered=$filtered)',
      (tester) async {
        final gateway = _FakeTasteGateway()
          ..browseError = AppFailure(
            FailureKind.internalError,
            apiCode: 'GRAPHQL_VALIDATION_FAILED',
          );
        final session = TasteSessionController(gateway: gateway)
          ..syncAccount('1');
        addTearDown(session.dispose);
        await session.loadSavedProfile();
        if (filtered) {
          session.applyIntent(const [
            TasteOverride(
              axis: TasteAxis.spicy,
              target: 1,
              weight: 3,
              maximum: 1,
            ),
          ]);
        }
        final content = _FakeContentGateway({
          '1': _samplePost(id: '1', dishName: 'Bún bò Huế'),
        });
        await tester.pumpWidget(
          MaterialApp(
            theme: buildAppTheme(),
            home: ContentHome(
              gateway: content,
              viewerId: '1',
              tasteSession: session,
              preferTaste: true,
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(
          find.text('Bún bò Huế'),
          filtered ? findsNothing : findsOneWidget,
        );
        if (!filtered) {
          await tester.tap(find.text('Hợp khẩu vị'));
          await tester.pumpAndSettle();
        }
        expect(
          find.text('Máy chủ chưa hỗ trợ gợi ý theo khẩu vị Thử lại'),
          findsOneWidget,
        );
        expect(session.hasHardConstraint, filtered);
      },
    );
  }
  test(
    'Temporary choice is reversible and never writes to the saved profile',
    () async {
      final gateway = _FakeTasteGateway();
      final session = TasteSessionController(gateway: gateway)
        ..syncAccount('1');
      await session.loadSavedProfile();
      final original = session.savedProfile;
      final feed = TasteFeedController(
        session: session,
        tracker: TasteEventTracker(session: session),
      );
      addTearDown(session.dispose);
      addTearDown(feed.dispose);
      TasteHit hit(String name, double score) => TasteHit(
        token: name,
        post: _samplePost(id: name, dishName: name),
        evidence: TasteEvidence.supported,
        matchScore: score,
        reasons: const [TasteReason.profileMatch],
        matchedAxes: const [TasteAxis.spicy, TasteAxis.sweet],
        missingAxes: const [],
        calibratedAxes: const [],
      );
      gateway.feedHits = [hit('Bún bò', 96), hit('Gà nướng', 93)];
      session.trail.search('gà');
      await feed.refresh();
      expect(feed.preferredToken, 'Gà nướng');
      expect(feed.reasonFor('Gà nướng'), isNotNull);
      session.setTrailEnabled(false);
      expect(feed.preferredToken, 'Bún bò');
      expect(feed.reasonFor('Gà nướng'), isNull);
      session.setTrailEnabled(true);
      expect(feed.preferredToken, 'Bún bò');
      session.trail.search('gà');
      session.applyIntent(const [
        TasteOverride(axis: TasteAxis.spicy, target: 1, maximum: 1, weight: 2),
      ]);
      await feed.refresh();
      expect(feed.preferredToken, 'Bún bò');
      expect(session.savedProfile, same(original));
      expect(gateway.profile, same(original));
      session.trail.search('gà');
      session.syncAccount('2');
      await feed.refresh();
      expect(feed.preferredToken, 'Bún bò');
    },
  );

  testWidgets('320dp, 200% — change one taste and preserve the other limit', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(320, 720);
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final s = TasteSessionController(gateway: _FakeTasteGateway());
    addTearDown(s.dispose);
    const limit = TasteOverride(
      axis: TasteAxis.sweet,
      target: 2,
      weight: 2,
      maximum: 3,
    );
    s.applyIntent(const [limit]);
    await tester.pumpWidget(
      MaterialApp(
        theme: buildAppTheme(),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: const TextScaler.linear(2)),
          child: child!,
        ),
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () => showTasteIntentSheet(context, session: s),
              child: const Text('Mở'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('Mở'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('0').first);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    await tester.ensureVisible(find.text('Áp dụng'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Áp dụng'));
    await tester.pumpAndSettle();
    expect(s.intent, contains(limit));
    expect(s.intent.first.target, 0);
    expect(tester.takeException(), isNull);
  });

  test('TasteSessionController handles 30m background expiry and account switch', () {
    var now = DateTime.utc(2026, 12, 31, 10, 0);
    final gateway = _FakeTasteGateway();
    final session = TasteSessionController(gateway: gateway, clock: () => now);
    session.syncAccount('1');
    final firstSessionId = session.sessionId;
    session.applyIntent(const <TasteOverride>[
      TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3, maximum: 1),
    ]);
    session.markHidden('p-1');

    // Short background (10 minutes) preserves temporary session intent.
    session.onAppBackgrounded();
    now = now.add(const Duration(minutes: 10));
    session.onAppResumed();
    expect(session.sessionId, firstSessionId);
    expect(session.hasIntent, isTrue);

    // 30+ minutes background resets temporary session & mints fresh sessionId.
    session.onAppBackgrounded();
    now = now.add(const Duration(minutes: 31));
    session.onAppResumed();
    expect(session.sessionId, isNot(firstSessionId));
    expect(session.hasIntent, isFalse);

    // Account switch clears hidden posts & profile cleanly.
    session.syncAccount('2');
    expect(session.isHidden('p-1'), isFalse);
    expect(session.savedProfile.revision, 0);
    session.dispose();
  });

  testWidgets(
    'H2: TasteEditorScreen keeps level 0 distinct from Bỏ qua, PopScope, and conflict',
    (tester) async {
      final gateway = _FakeTasteGateway()..conflictNextPut = true;
      final session = TasteSessionController(gateway: gateway);
      session.syncAccount('1');
      await session.loadSavedProfile();

      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: TasteEditorScreen(session: session),
        ),
      );
      await tester.pumpAndSettle();

      // Tap level 0 for Spicy (first '0' chip)
      await tester.tap(find.text('0').first);
      await tester.pumpAndSettle();

      // Save triggers CONFLICT -> shows reload button instead of faking success
      await tester.scrollUntilVisible(find.text('Lưu'), 200);
      await tester.tap(find.text('Lưu'));
      await tester.pumpAndSettle();
      expect(find.text('Tải bản mới nhất'), findsOneWidget);

      // Tap Lưu again -> succeeds with revision 2 and SPICY target == 0
      await tester.scrollUntilVisible(find.text('Lưu'), 200);
      await tester.tap(find.text('Lưu'));
      await tester.pumpAndSettle();
      expect(gateway.profile.revision, 2);
      expect(gateway.profile.forAxis(TasteAxis.spicy)?.target, 0);
      session.dispose();
    },
  );

  testWidgets('H2: ProfileScreen shows Khẩu vị của tôi only for owner', (
    tester,
  ) async {
    var opened = false;
    final transport = _stubTransport();
    final ownerCtrl = ProfileController(
      ProfileRepository(transport),
      userId: '1',
    );
    await tester.pumpWidget(
      MaterialApp(
        theme: buildAppTheme(),
        home: ProfileScreen(
          key: const ValueKey('owner'),
          controller: ownerCtrl,
          isOwner: true,
          onOpenTasteProfile: () => opened = true,
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Khẩu vị của tôi'), findsOneWidget);
    await tester.tap(find.text('Khẩu vị của tôi'));
    expect(opened, isTrue);

    final strangerCtrl = ProfileController(
      ProfileRepository(transport),
      userId: '1',
    );
    await tester.pumpWidget(
      MaterialApp(
        theme: buildAppTheme(),
        home: ProfileScreen(
          key: const ValueKey('stranger'),
          controller: strangerCtrl,
          isOwner: false,
          onOpenTasteProfile: () {},
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Khẩu vị của tôi'), findsNothing);
    ownerCtrl.dispose();
    strangerCtrl.dispose();
  });

  testWidgets(
    'D1/T02/T19: ContentHome Hợp khẩu vị tab keeps LATEST/TRENDING intact, hides with undo, no overflow on 320dp 200% text',
    (tester) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final postB = _samplePost(id: 'B', dishName: 'Bún bò B ít cay');
      final contentGateway = _FakeContentGateway(<String, PostData>{
        'B': postB,
      });
      final tasteGateway = _FakeTasteGateway()
        ..feedHits = <TasteHit>[
          TasteHit(
            token: 'tok-B',
            post: postB,
            evidence: TasteEvidence.supported,
            matchScore: 93.75,
            reasons: const <TasteReason>[TasteReason.profileMatch],
            matchedAxes: const <TasteAxis>[TasteAxis.spicy, TasteAxis.sweet],
            missingAxes: const <TasteAxis>[],
            calibratedAxes: const <TasteAxis>[],
          ),
        ];
      final session = TasteSessionController(gateway: tasteGateway);
      session.syncAccount('1');
      final tracker = TasteEventTracker(
        session: session,
        dwellDuration: const Duration(milliseconds: 50),
      );

      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: const TextScaler.linear(2.0)),
            child: child!,
          ),
          home: ContentHome(
            gateway: contentGateway,
            viewerId: '1',
            tasteSession: session,
            tasteTracker: tracker,
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Switch to Hợp khẩu vị (never calls FeedController.setMode('FOR_YOU'))
      await tester.ensureVisible(find.text('Hợp khẩu vị'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Hợp khẩu vị'));
      await tester.pump(const Duration(milliseconds: 120));
      await tester.pumpAndSettle();

      expect(
        contentGateway.feedModes,
        everyElement(isIn(<String>['LATEST', 'TRENDING'])),
      );
      expect(find.text('Hợp 93.75%'), findsNothing);
      expect(find.text('Chọn vị'), findsOneWidget);
      final more = find.byTooltip('Vì sao chọn món này?');
      await tester.scrollUntilVisible(
        more,
        160,
        scrollable: find
            .descendant(
              of: find.byType(CustomScrollView),
              matching: find.byType(Scrollable),
            )
            .first,
      );
      await tester.pumpAndSettle();
      await tester.tap(more);
      await tester.pumpAndSettle();
      expect(find.text('Điểm khớp 93,75/100'), findsOneWidget);
      await tester.ensureVisible(find.text('Đóng'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Đóng'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);

      // Hide post immediately + Undo snackbar
      await tester.ensureVisible(find.byTooltip('Không quan tâm'));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Không quan tâm'));
      await tester.pumpAndSettle();
      expect(find.text('Bún bò B ít cay'), findsNothing);
      expect(find.text('Hoàn tác'), findsOneWidget);
      expect(
        tasteGateway.recordedEvents.any(
          (e) => e.action == TasteAction.notInterested,
        ),
        isTrue,
      );
      session.dispose();
    },
  );

  testWidgets(
    'H3: Search taste mode and NearbyPanel Xem món open exact evidence post',
    (tester) async {
      final post = _samplePost(id: '501', dishName: 'Bún bò Huế O Xuân');
      final tasteGateway = _FakeTasteGateway()
        ..searchHits = <TasteHit>[
          TasteHit(
            token: 'tok-s1',
            post: post,
            evidence: TasteEvidence.supported,
            matchScore: 95,
            reasons: const <TasteReason>[TasteReason.sessionMatch],
            matchedAxes: const <TasteAxis>[TasteAxis.spicy],
            missingAxes: const <TasteAxis>[],
            calibratedAxes: const <TasteAxis>[],
          ),
        ]
        ..nearbyHits = <TasteHit>[
          TasteHit(
            token: 'tok-n1',
            post: post,
            place: const TastePlaceHit(
              id: '50',
              name: 'Bún Bò O Xuân',
              distanceMeters: 420,
              latitude: 10.778,
              longitude: 106.701,
            ),
            evidence: TasteEvidence.supported,
            matchScore: 92,
            reasons: const <TasteReason>[TasteReason.nearby],
            matchedAxes: const <TasteAxis>[TasteAxis.spicy],
            missingAxes: const <TasteAxis>[],
            calibratedAxes: const <TasteAxis>[],
          ),
        ];
      final session = TasteSessionController(gateway: tasteGateway);
      session.syncAccount('1');
      session.applyIntent(const <TasteOverride>[
        TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3),
      ]);

      String? openedPostId;
      final transport = _stubTransport();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: DiscoverySearchScreen(
            repository: DiscoverySearchRepository(transport),
            initialQuery: 'bún bò',
            tasteSession: session,
            onOpenPost: (id) => openedPostId = id,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Bún bò Huế O Xuân'), findsOneWidget);
      await tester.tap(find.text('Bún bò Huế O Xuân'));
      expect(openedPostId, '501');

      // NearbyPanel with manual area selector + Xem món callback
      openedPostId = null;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: NearbyPanel(
                repository: DiscoveryRepository(transport),
                locate: () async => null,
                onSearch: (_) {},
                onOpenPost: (id) => openedPostId = id,
                tasteSession: session,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Quận 1, TP.HCM'), findsOneWidget);
      await tester.ensureVisible(find.text('Quận 1, TP.HCM'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Quận 1, TP.HCM'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Bún bò Huế O Xuân'), findsOneWidget);
      await tester.ensureVisible(find.textContaining('Bún bò Huế O Xuân'));
      await tester.pumpAndSettle();
      await tester.tap(find.textContaining('Bún bò Huế O Xuân'));
      expect(openedPostId, '501');
      session.dispose();
    },
  );

  testWidgets(
    'D4/T07/T08: PostDetailScreen shows grounded step 3, AI adjust on click, feedback & RATE_LEVEL',
    (tester) async {
      final post = _samplePost(
        id: '501',
        dishName: 'Bún bò nấu nhà',
        withRecipe: true,
      );
      final contentGateway = _FakeContentGateway(<String, PostData>{
        '501': post,
      });
      final tasteGateway = _FakeTasteGateway();
      final session = TasteSessionController(gateway: tasteGateway);
      session.syncAccount('1');
      final tracker = TasteEventTracker(session: session);

      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: PostDetailScreen(
            id: '501',
            gateway: contentGateway,
            viewerId: '1',
            tasteSession: session,
            tasteTracker: tracker,
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Detail query NEVER calls AdjustRecipe automatically
      expect(tasteGateway.adjustCalls, 0);
      expect(find.text('Gợi ý theo khẩu vị của bạn'), findsOneWidget);
      expect(find.text('Cay · Bước 2'), findsOneWidget);
      expect(find.text('Chỉnh theo khẩu vị'), findsOneWidget);

      final pageScroll = find.byType(Scrollable).first;

      // Explicit tap invokes AdjustRecipe with optional servings and shows diff
      await tester.scrollUntilVisible(
        find.byType(TextField),
        200,
        scrollable: pageScroll,
      );
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '4');
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('Chỉnh theo khẩu vị'),
        200,
        scrollable: pageScroll,
      );
      await tester.ensureVisible(find.text('Chỉnh theo khẩu vị'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Chỉnh theo khẩu vị'));
      await tester.pumpAndSettle();
      expect(tasteGateway.adjustCalls, 1);
      expect(tasteGateway.lastAdjustServings, 4);
      expect(find.textContaining('Bước gốc: Nêm sa tế vừa ăn'), findsOneWidget);

      // Post-cook feedback & Discard draft
      await tester.scrollUntilVisible(
        find.text('Vẫn quá cay'),
        200,
        scrollable: pageScroll,
      );
      await tester.tap(find.text('Vẫn quá cay'));
      await tester.pumpAndSettle();
      expect(
        tasteGateway.recordedEvents.any((e) => e.action == TasteAction.tooHigh),
        isTrue,
      );

      await tester.tap(find.text('Bỏ bản chỉnh'));
      await tester.pumpAndSettle();
      expect(tasteGateway.discardCalls, 1);

      // Recommendation MATCH feedback (P1-2)
      await tester.scrollUntilVisible(
        find.text('Hợp vị'),
        200,
        scrollable: pageScroll,
      );
      await tester.tap(find.text('Hợp vị'));
      await tester.pumpAndSettle();
      expect(
        tasteGateway.recordedEvents.any((e) => e.action == TasteAction.match),
        isTrue,
      );

      // Standalone RATE_LEVEL 0 (distinct from unrated)
      await tester.ensureVisible(find.text('Chấm vị sau khi ăn'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Chấm vị sau khi ăn'));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('Gửi mức đã nếm'),
        200,
        scrollable: pageScroll,
      );
      await tester.tap(find.text('0').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Gửi mức đã nếm'));
      await tester.pumpAndSettle();
      expect(
        tasteGateway.recordedEvents.any(
          (e) => e.action == TasteAction.rateLevel && e.perceivedLevel == 0,
        ),
        isTrue,
      );
      session.dispose();
    },
  );

  test('P1-3: markHidden preserves generation/scroll & TasteFeedController auto-follows emptied page', () async {
    final post2 = _samplePost(id: 'p-2', dishName: 'Bún bò trang 2');
    final gateway = _FakeTasteGateway()
      ..scriptedFeedPages = <TastePage>[
        const TastePage(
          requestId: 'r-1',
          strategy: TasteStrategy.personalized,
          policyVersion: 'H-3.1',
          usedDefaultLocation: false,
          hits: <TasteHit>[],
          endCursor: 'cur-1',
          hasNextPage: true,
        ),
        TastePage(
          requestId: 'r-2',
          strategy: TasteStrategy.personalized,
          policyVersion: 'H-3.1',
          usedDefaultLocation: false,
          hits: <TasteHit>[
            TasteHit(
              token: 'tok-2',
              post: post2,
              evidence: TasteEvidence.limited,
              matchScore: 90,
              reasons: const <TasteReason>[TasteReason.sessionMatch],
              matchedAxes: const <TasteAxis>[TasteAxis.spicy],
              missingAxes: const <TasteAxis>[],
              calibratedAxes: const <TasteAxis>[],
            ),
          ],
          hasNextPage: false,
        ),
      ];
    final session = TasteSessionController(gateway: gateway);
    session.syncAccount('1');
    final tracker = TasteEventTracker(session: session);
    final feedCtrl = TasteFeedController(session: session, tracker: tracker);

    await feedCtrl.refresh();
    expect(gateway.browseCalls, 2);
    expect(feedCtrl.hits.map((h) => h.post.id), <String>['p-2']);

    final genBeforeHide = session.generation;
    final callsBeforeHide = gateway.browseCalls;
    await feedCtrl.hideHit(feedCtrl.hits.first);
    expect(session.generation, genBeforeHide);
    expect(gateway.browseCalls, callsBeforeHide);
    expect(feedCtrl.hits, isEmpty);

    feedCtrl.dispose();
    session.dispose();
  });

  test('F1/F2: Guest->login captures one-time pendingGuestIntent & TasteEventTracker drops queue on account switch', () async {
    final gateway = _FakeTasteGateway();
    final session = TasteSessionController(gateway: gateway);
    final tracker = TasteEventTracker(session: session);

    // Guest selects temporary intent.
    session.applyIntent(const <TasteOverride>[
      TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3, maximum: 1),
    ]);
    expect(session.hasIntent, isTrue);

    // Guest logs in as Account 1 -> intent is NOT silently copied, captured as pendingGuestIntent.
    session.syncAccount('1');
    expect(session.hasIntent, isFalse);
    expect(session.hasPendingGuestIntent, isTrue);
    expect(session.pendingGuestIntent.single.axis, TasteAxis.spicy);

    // Accept applies intent once and clears pending banner.
    session.acceptPendingGuestIntent();
    expect(session.hasPendingGuestIntent, isFalse);
    expect(session.hasIntent, isTrue);

    // Queue an event for Account 1 via transient failure so it stays pending for retry.
    gateway.failNextRecordEvents = true;
    await tracker.sendImmediate(
      TasteEventDraft(
        eventId: 'ev-acct-1',
        token: 'tok-a',
        action: TasteAction.impression,
        observedAt: DateTime.utc(2026, 12, 31, 10, 0),
      ),
    );
    expect(tracker.queuedCount, 1);

    // Switching to Account 2 must drop queued events from Account 1 before flushing.
    session.syncAccount('2');
    await tracker.flush();
    expect(tracker.queuedCount, 0);
    expect(gateway.recordedEvents, isEmpty);

    // Switching to guest clears pendingGuestIntent and intent cleanly.
    session.syncAccount(null);
    expect(session.hasPendingGuestIntent, isFalse);
    expect(session.hasIntent, isFalse);
    session.dispose();
  });

  testWidgets(
    'F8: TasteRecipePanel drops mismatched activeDraft & renders single servings TextField for multiple hints',
    (tester) async {
      final post = _samplePost(
        id: '502',
        dishName: 'Bún riêu nấu nhà',
        withRecipe: true,
      );
      final contentGateway = _FakeContentGateway(<String, PostData>{
        '502': post,
      });
      final tasteGateway = _FakeTasteGateway()
        ..detailResponse = const TasteDetail(
          token: 'td-stale',
          recipeVersion: 'rv-502',
          hints: <TasteHint>[
            TasteHint(
              axis: TasteAxis.spicy,
              ingredientIndex: 1,
              stepIndex: 1,
              description: 'Giảm sa tế ở bước 2.',
            ),
            TasteHint(
              axis: TasteAxis.sweet,
              ingredientIndex: 2,
              stepIndex: 2,
              description: 'Giảm đường ở bước 3.',
            ),
          ],
          canAdjust: true,
          activeDraft: TasteAdjustment(
            draftId: 'drf-stale',
            recipeVersion: 'rv-502',
            axis: TasteAxis.spicy,
            stepIndex: 1,
            originalStep: 'Nội dung cũ không còn khớp',
            suggestion: 'Gợi ý cũ không được phép hiện',
          ),
        );
      final session = TasteSessionController(gateway: tasteGateway);
      session.syncAccount('1');
      final tracker = TasteEventTracker(session: session);

      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: PostDetailScreen(
            id: '502',
            gateway: contentGateway,
            viewerId: '1',
            tasteSession: session,
            tasteTracker: tracker,
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Mismatched originalStep must NOT display stale draft or feedback buttons.
      expect(find.text('Gợi ý cũ không được phép hiện'), findsNothing);
      expect(find.text('Vẫn quá cay'), findsNothing);
      // Multiple hints share ONE servings TextField (never duplicated per hint).
      expect(find.byType(TextField), findsOneWidget);
      session.dispose();
    },
  );

  testWidgets(
    'F7: ContentHome plain Back from PostDetailScreen does not refresh feed',
    (tester) async {
      final post = _samplePost(id: 'p-1', dishName: 'Bánh cuốn nóng');
      final contentGateway = _FakeContentGateway(<String, PostData>{
        'p-1': post,
      });
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: ContentHome(gateway: contentGateway, viewerId: '1'),
        ),
      );
      await tester.pumpAndSettle();
      final initialFeedCalls = contentGateway.feedModes.length;

      await tester.tap(find.text('Bánh cuốn nóng'));
      await tester.pumpAndSettle();
      expect(find.byType(PostDetailScreen), findsOneWidget);

      // Plain Back pops without changed == true -> feed must NOT reload.
      Navigator.of(tester.element(find.byType(PostDetailScreen))).pop();
      await tester.pumpAndSettle();
      expect(contentGateway.feedModes.length, initialFeedCalls);
    },
  );

  testWidgets(
    'F6: ProfileScreen 320dp @ 200% font scale zero overflow & Đã lưu tab opens collections',
    (tester) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      var openedCollections = false;
      final transport = _stubTransport();
      final ctrl = ProfileController(ProfileRepository(transport), userId: '1');
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: const TextScaler.linear(2.0)),
            child: child!,
          ),
          home: ProfileScreen(
            controller: ctrl,
            isOwner: true,
            onOpenTasteProfile: () {},
            onOpenCollections: () => openedCollections = true,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);

      await tester.scrollUntilVisible(
        find.text('Đã lưu'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Đã lưu'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text('Mở bộ sưu tập'), findsOneWidget);
      await tester.ensureVisible(find.text('Mở bộ sưu tập'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Mở bộ sưu tập'));
      expect(openedCollections, isTrue);
      ctrl.dispose();
    },
  );

  testWidgets(
    'F9/F10: Search taste pagination loads page 2 & NearbyPanel shows manual area title in standard mode',
    (tester) async {
      final post1 = _samplePost(id: 's-1', dishName: 'Bún bò trang 1');
      final post2 = _samplePost(id: 's-2', dishName: 'Bún bò trang 2');
      final tasteGateway = _FakeTasteGateway()
        ..scriptedSearchPages = <TastePage>[
          TastePage(
            requestId: 'sr-1',
            strategy: TasteStrategy.personalized,
            policyVersion: 'H-3.1',
            usedDefaultLocation: false,
            hits: <TasteHit>[
              TasteHit(
                token: 'tok-s1',
                post: post1,
                evidence: TasteEvidence.supported,
                matchScore: 95,
                reasons: const <TasteReason>[TasteReason.sessionMatch],
                matchedAxes: const <TasteAxis>[TasteAxis.spicy],
                missingAxes: const <TasteAxis>[],
                calibratedAxes: const <TasteAxis>[],
              ),
            ],
            endCursor: 'search-cur-1',
            hasNextPage: true,
          ),
          TastePage(
            requestId: 'sr-2',
            strategy: TasteStrategy.personalized,
            policyVersion: 'H-3.1',
            usedDefaultLocation: false,
            hits: <TasteHit>[
              TasteHit(
                token: 'tok-s2',
                post: post2,
                evidence: TasteEvidence.supported,
                matchScore: 88,
                reasons: const <TasteReason>[TasteReason.profileMatch],
                matchedAxes: const <TasteAxis>[TasteAxis.spicy],
                missingAxes: const <TasteAxis>[],
                calibratedAxes: const <TasteAxis>[],
              ),
            ],
            hasNextPage: false,
          ),
        ];
      final session = TasteSessionController(gateway: tasteGateway);
      session.syncAccount('1');
      session.applyIntent(const <TasteOverride>[
        TasteOverride(axis: TasteAxis.spicy, target: 1, weight: 3),
      ]);
      final tracker = TasteEventTracker(session: session);
      final transport = _stubTransport();

      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: DiscoverySearchScreen(
            repository: DiscoverySearchRepository(transport),
            initialQuery: 'bún bò',
            tasteSession: session,
            tasteTracker: tracker,
            onOpenPost: (_) {},
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Bún bò trang 1'), findsOneWidget);
      expect(find.text('Xem thêm'), findsOneWidget);

      await tester.tap(find.text('Xem thêm'));
      await tester.pumpAndSettle();
      expect(find.text('Bún bò trang 2'), findsOneWidget);
      expect(find.text('Xem thêm'), findsNothing);

      // Standard (non-taste) NearbyPanel shows manual area label when selected.
      final nearbyTransport = GraphQLTransport(
        endpoint: Uri.parse('http://localhost:18080/graphql'),
        session: MemorySessionStore(),
        client: MockClient((request) async {
          final body = jsonDecode(request.body) as Map<String, Object?>;
          final vars = body['variables'] as Map<String, Object?>? ?? const {};
          final hasCoords = vars['location'] is Map<String, Object?>;
          return http.Response(
            jsonEncode(<String, Object?>{
              'data': <String, Object?>{
                'nearbyPlaces': <String, Object?>{
                  'usedDefaultLocation': !hasCoords,
                  'places': <Object?>[],
                },
              },
            }),
            200,
            headers: <String, String>{'content-type': 'application/json'},
          );
        }),
      );
      session.clearIntent();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: NearbyPanel(
                repository: DiscoveryRepository(nearbyTransport),
                locate: () async => null,
                onSearch: (_) {},
                tasteSession: session,
                tasteTracker: tracker,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Quận 1, TP.HCM'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Quận 1, TP.HCM'));
      await tester.pumpAndSettle();
      expect(find.text('Trong 5 km quanh Quận 1, TP.HCM'), findsOneWidget);
      session.dispose();
    },
  );
}

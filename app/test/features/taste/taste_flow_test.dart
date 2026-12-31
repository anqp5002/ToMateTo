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
  List<TastePage>? scriptedFeedPages;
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
    if (surface == TasteSurface.feed &&
        scriptedFeedPages != null &&
        scriptedFeedPages!.isNotEmpty) {
      return Result.success(scriptedFeedPages!.removeAt(0));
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
                stepIndex: 2,
                description: 'Giảm sa tế ở bước 3 để ít cay hơn.',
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
        stepIndex: 2,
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
      expect(find.text('Hợp 93.75%'), findsOneWidget);
      expect(find.text('Ít cay hôm nay'), findsOneWidget);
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
      expect(find.text('Xem món'), findsOneWidget);
      await tester.tap(find.text('Xem món'));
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
      expect(find.text('Cay · Bước 3'), findsOneWidget);
      expect(find.text('Gợi ý điều chỉnh bằng AI'), findsOneWidget);

      final pageScroll = find.byType(Scrollable).first;

      // Explicit tap invokes AdjustRecipe with optional servings and shows diff
      await tester.scrollUntilVisible(
        find.text('Gợi ý điều chỉnh bằng AI'),
        200,
        scrollable: pageScroll,
      );
      await tester.enterText(find.byType(TextField), '4');
      await tester.tap(find.text('Gợi ý điều chỉnh bằng AI'));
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
}

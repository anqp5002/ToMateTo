import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/core/failure/app_failure.dart';
import 'package:tomateto/core/result/result.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/features/discovery/assistant_controller.dart';
import 'package:tomateto/features/discovery/assistant_screen.dart';
import 'package:tomateto/features/discovery/search_repository.dart';
import 'package:tomateto/features/discovery/search_screen.dart';
import 'package:tomateto/features/social/like_button.dart';
import 'package:tomateto/features/social/post_action.dart';
import 'package:tomateto/features/social/save_button.dart';
import 'package:tomateto/features/social/social_repository.dart';

import 'features/social/fake_social_transport.dart';

Map<String, Object> _history(String status) => {
  'assistantHistory': {
    'edges': [
      {
        'node': {
          'id': 'r',
          'role': 'assistant',
          'status': status,
          'content': 'Phở',
        },
      },
    ],
  },
};

const _collections = {
  'myCollections': {
    'edges': [
      {
        'cursor': 'A',
        'node': {'id': 'A', 'name': 'Bộ A', 'isDefault': false, 'itemCount': 1},
      },
      {
        'cursor': 'B',
        'node': {'id': 'B', 'name': 'Bộ B', 'isDefault': false, 'itemCount': 1},
      },
    ],
    'pageInfo': {'hasNextPage': false, 'endCursor': 'B'},
  },
};

void _target(WidgetTester t, Finder finder, {double min = 48}) {
  final size = t.getSize(finder);
  expect(size.width, greaterThanOrEqualTo(min), reason: '$finder width $size');
  expect(
    size.height,
    greaterThanOrEqualTo(min),
    reason: '$finder height $size',
  );
}

void main() {
  test(
    'A predicate exception returns a failure even when the read succeeds',
    () async {
      final a = PostAction(false);
      addTearDown(a.dispose);
      var reads = 0;
      final failure = await a.write(
        true,
        () async => const Result.success(true),
        needsRead: (_) => throw StateError('predicate'),
        readBack: () async {
          reads++;
          return const Result.success(true);
        },
      );
      expect(failure?.kind, FailureKind.outcomeUnknown);
      expect(reads, 1);
      expect(a.busy, isFalse);
      expect(a.stale, isFalse);
      expect(a.unverified, isFalse);
      expect(a.reconciled, isTrue);
      expect(a.value, isTrue);
    },
  );

  test('A read throwing after a successful mutation is recoverable', () async {
    final a = PostAction(false);
    addTearDown(a.dispose);
    final failure = await a.write(
      true,
      () async => const Result.success(true),
      needsRead: (_) => true,
      readBack: () => throw StateError('read'),
    );
    expect(failure?.kind, FailureKind.outcomeUnknown);
    expect(a.busy, isFalse);
    expect(a.unverified, isTrue);
    expect(await a.refresh(() async => const Result.success(true)), isNull);
    expect(a.unverified, isFalse);
    expect(a.value, isTrue);
  });

  test('A confirmed write without a reader keeps the server result', () async {
    final a = PostAction(false);
    addTearDown(a.dispose);
    final failure = await a.write(
      false,
      () async => const Result.success(true),
      needsRead: (_) => true,
    );
    expect(failure, isNull);
    expect(a.value, isTrue);
    expect(a.unverified, isFalse);
    expect(a.busy, isFalse);
  });

  testWidgets('Queue timeout removes the waiter without losing a slot', (
    t,
  ) async {
    final queue = OutcomeReconciler();
    final gate = Completer<void>();
    final held = [for (var i = 0; i < 3; i++) queue.run(() => gate.future)];
    final a = PostAction(false);
    addTearDown(a.dispose);
    var expiredCalls = 0;
    final result = a.write(
      true,
      () async => const Result.success(true),
      needsRead: (_) => true,
      readBack: () => queue.run(() async {
        expiredCalls++;
        return const Result.success(true);
      }),
    );
    await t.pump();
    expect(a.busy, isTrue);
    await t.pump(OutcomeReconciler.queueTimeout);
    expect((await result)?.kind, FailureKind.outcomeUnknown);
    expect(a.busy, isFalse);
    expect(a.stale, isTrue);
    final nextGate = Completer<void>();
    var active = 0;
    final next = [
      for (var i = 0; i < 3; i++)
        queue.run(() {
          active++;
          return nextGate.future;
        }),
    ];
    gate.complete();
    await Future.wait(held);
    await t.pump();
    expect(active, 3);
    expect(expiredCalls, 0);
    nextGate.complete();
    await Future.wait(next);
    expect(
      await a.refresh(() => queue.run(() async => const Result.success(true))),
      isNull,
    );
    expect(a.stale, isFalse);
  });

  testWidgets(
    'An explicit null post releases like verification and signals unavailable',
    (t) async {
      final fake = FakeSocialTransport()
        ..enqueueNetworkError()
        ..enqueueData({'post': null});
      final like = LikeController(
        repository: SocialRepository(fake.transport),
        postId: 'p',
        initialLiked: false,
        initialLikeCount: 2,
      );
      addTearDown(like.dispose);
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(body: LikeButton(controller: like)),
        ),
      );
      await t.tap(find.byKey(const Key('like_button')));
      await t.pumpAndSettle();
      expect(like.lastFailure?.kind, FailureKind.notAvailable);
      expect(like.stale, isFalse);
      expect(like.isSubmitting, isFalse);
      expect(like.liked, isFalse);
      expect(find.text('Nội dung này không còn khả dụng.'), findsOneWidget);
      expect(find.text('Để sau'), findsNothing);
      expect(fake.calls, hasLength(2));
    },
  );

  test('A missing post key is not proof that a post was removed', () async {
    final fake = FakeSocialTransport()
      ..enqueueNetworkError()
      ..enqueueData({})
      ..enqueueGraphQLError('NOT_FOUND');
    final like = LikeController(
      repository: SocialRepository(fake.transport),
      postId: 'p',
      initialLiked: false,
      initialLikeCount: 2,
    );
    addTearDown(like.dispose);
    expect((await like.setLiked(true))?.kind, FailureKind.outcomeUnknown);
    expect(like.stale, isTrue);
    expect((await like.refresh())?.kind, FailureKind.notFound);
    expect(like.stale, isFalse);
    expect(like.isSubmitting, isFalse);
    expect(fake.calls, hasLength(3));
  });

  testWidgets('Deferred save stays visibly unverified until confirmed', (
    t,
  ) async {
    final fake = FakeSocialTransport()
      ..enqueueNetworkError()
      ..enqueueNetworkError()
      ..enqueueData({
        'savePost': {'saved': true, 'collectionId': 'A'},
      });
    final save = SaveController(
      repository: SocialRepository(fake.transport),
      postId: 'p',
      initialSaved: false,
    );
    addTearDown(save.dispose);
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(body: SaveButton(controller: save)),
      ),
    );
    await save.saveToCollection(collectionId: 'A');
    save.dismissStale();
    await t.pumpAndSettle();
    expect(find.byTooltip('Chưa xác nhận với máy chủ'), findsOneWidget);
    expect(find.byIcon(Icons.schedule), findsOneWidget);
    expect(save.unverified, isTrue);
    expect(save.stale, isFalse);
    expect(fake.calls, hasLength(2));
    expect(await save.saveToCollection(collectionId: 'A'), isNull);
    await t.pumpAndSettle();
    expect(save.unverified, isFalse);
    expect(find.byTooltip('Chưa xác nhận với máy chủ'), findsNothing);
    expect(save.saved, isTrue);
  });

  test(
    'A throwing verification or predicate cannot strand the action',
    () async {
      final a = PostAction(false);
      addTearDown(a.dispose);
      final failure = await a.write(
        true,
        () async => const Result.success(true),
        needsRead: (_) => throw StateError('predicate'),
        readBack: () async => throw StateError('read'),
      );
      expect(failure?.kind, FailureKind.outcomeUnknown);
      expect(a.busy, isFalse);
      expect(a.stale, isTrue);
      expect(a.value, isFalse);
      final read = Completer<Result<bool>>();
      final first = a.refresh(() => read.future);
      expect(
        (await a.refresh(() => throw StateError('overlap')))?.kind,
        FailureKind.conflict,
      );
      read.complete(const Result.success(true));
      expect(await first, isNull);
      expect(a.busy, isFalse);
      expect(a.stale, isFalse);
      expect(a.reconciled, isTrue);
      expect(a.value, isTrue);
    },
  );

  testWidgets('Three failed reads can be deferred without another write', (
    t,
  ) async {
    final fake = FakeSocialTransport();
    for (int i = 0; i < 4; i++) {
      fake.enqueueNetworkError();
    }
    final like = LikeController(
      repository: SocialRepository(fake.transport),
      postId: 'p',
      initialLiked: false,
      initialLikeCount: 2,
    );
    addTearDown(like.dispose);
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(body: LikeButton(controller: like)),
      ),
    );
    for (int i = 0; i < 3; i++) {
      await t.tap(find.byKey(const Key('like_button')));
      await t.pumpAndSettle();
      expect(like.stale, isTrue);
      expect(like.isSubmitting, isFalse);
    }
    expect(
      fake.calls.where((c) => c.query.contains('ReadPostLike')),
      hasLength(3),
    );
    await t.tap(find.text('Để sau'));
    await t.pumpAndSettle();
    expect(like.stale, isFalse);
    expect(like.liked, isFalse);
    expect(like.unverified, isTrue);
    expect(find.byTooltip('Chưa xác nhận với máy chủ'), findsOneWidget);
    expect(find.byIcon(Icons.schedule), findsOneWidget);
    expect(fake.calls, hasLength(4));
    fake.enqueueData({
      'setLike': {'postId': 'p', 'liked': true, 'likeCount': 3},
    });
    await t.tap(find.byKey(const Key('like_button')));
    await t.pumpAndSettle();
    expect(like.liked, isTrue);
    expect(like.unverified, isFalse);
    expect(find.byTooltip('Chưa xác nhận với máy chủ'), findsNothing);
    expect(fake.calls, hasLength(5));
  });

  testWidgets(
    'Expired session during a read hands off once without repeating the mutation',
    (t) async {
      final fake = FakeSocialTransport()
        ..enqueueNetworkError()
        ..enqueueGraphQLError('UNAUTHENTICATED');
      final like = LikeController(
        repository: SocialRepository(fake.transport),
        postId: 'p',
        initialLiked: false,
        initialLikeCount: 2,
      );
      addTearDown(like.dispose);
      int logins = 0;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: LikeButton(controller: like, onAuthRequired: () => logins++),
          ),
        ),
      );
      await t.tap(find.byKey(const Key('like_button')));
      await t.pumpAndSettle();
      expect(fake.calls, hasLength(2));
      expect(logins, 1);
      expect(like.stale, isFalse);
      expect(like.isSubmitting, isFalse);
      expect(like.lastFailure?.kind, FailureKind.unauthenticated);
    },
  );

  test(
    'Failed save read recovers on manual refresh without re-saving',
    () async {
      final fake = FakeSocialTransport()
        ..enqueueNetworkError()
        ..enqueueNetworkError()
        ..enqueueData({
          'savedCollection': {
            'id': 'B',
            'name': 'B',
            'isDefault': false,
            'itemCount': 1,
          },
        });
      final c = SaveController(
        repository: SocialRepository(fake.transport),
        postId: 'p',
        initialSaved: false,
      );
      addTearDown(c.dispose);
      expect(
        (await c.saveToCollection(collectionId: 'B'))?.kind,
        FailureKind.outcomeUnknown,
      );
      expect(c.stale, isTrue);
      expect(await c.refresh(), isNull);
      expect(c.collectionId, 'B');
      expect(c.saved, isTrue);
      expect(c.reconciled, isTrue);
      expect(
        fake.calls.where((c) => c.query.contains('savePost')),
        hasLength(1),
      );
    },
  );

  test('Verification is FIFO, bounded and releases a failed slot', () async {
    final queue = OutcomeReconciler();
    final gate = Completer<void>();
    final started = <int>[];
    int active = 0, peak = 0;
    final tasks = [
      for (int i = 0; i < 9; i++)
        queue
            .run(() async {
              started.add(i);
              active++;
              if (active > peak) peak = active;
              await gate.future;
              active--;
              if (i == 1) throw StateError('read');
              return i;
            })
            .catchError((Object e) => -1),
    ];
    expect(started, [0, 1, 2]);
    gate.complete();
    expect(await Future.wait(tasks), [0, -1, 2, 3, 4, 5, 6, 7, 8]);
    expect(started, List.generate(9, (i) => i));
    expect(peak, 3);
  });

  testWidgets(
    'Removing A sends B to View collection and keeps the picker accessible',
    (t) async {
      final fake = FakeSocialTransport()
        ..enqueueData(_collections)
        ..enqueueData({
          'removeSavedPost': {'saved': false, 'collectionId': 'A'},
        })
        ..enqueueData({
          'savedCollection': {
            'id': 'B',
            'name': 'B',
            'isDefault': false,
            'itemCount': 1,
          },
        });
      final save = SaveController(
        repository: SocialRepository(fake.transport),
        postId: 'p',
        initialSaved: true,
        initialCollectionId: 'A',
      );
      addTearDown(save.dispose);
      String? opened;
      await t.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SaveButton(
              controller: save,
              onViewCollection: (id) => opened = id,
            ),
          ),
        ),
      );
      await t.tap(find.byKey(const Key('save_button')));
      await t.pumpAndSettle();
      _target(t, find.byTooltip('Đóng'));
      await t.tap(find.textContaining('Bỏ lưu khỏi'));
      await t.pumpAndSettle();
      expect(save.collectionId, 'B');
      _target(t, find.byType(SnackBarAction));
      await t.tap(find.text('Xem bộ sưu tập'));
      await t.pumpAndSettle();
      expect(opened, 'B');
      expect(fake.calls, hasLength(3));
    },
  );

  testWidgets('Pending refresh is a query and does not retry or send', (
    t,
  ) async {
    final fake = FakeSocialTransport()
      ..enqueueData({
        'assistantSessions': {
          'edges': [
            {
              'node': {'id': 's'},
            },
          ],
        },
      })
      ..enqueueData(_history('PENDING'))
      ..enqueueData(_history('OK'));
    await t.pumpWidget(
      MaterialApp(
        theme: buildAppTheme(),
        home: AssistantScreen(repository: AssistantRepository(fake.transport)),
      ),
    );
    await t.pumpAndSettle();
    _target(t, find.byTooltip('Gửi câu hỏi'));
    await t.tap(find.text('Hội thoại #s'));
    await t.pumpAndSettle();
    expect(find.byTooltip('Thử lại phản hồi'), findsNothing);
    await t.tap(find.text('Kiểm tra lại'));
    await t.pumpAndSettle();
    expect(find.text('Kiểm tra lại'), findsNothing);
    expect(fake.calls, hasLength(3));
    expect(fake.calls.every((c) => c.query.trim().startsWith('query')), isTrue);
  });

  testWidgets('Search type and back targets reach 48 px', (t) async {
    final fake = FakeSocialTransport();
    await t.pumpWidget(
      MaterialApp(
        theme: buildAppTheme(),
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () => Navigator.push(
                context,
                MaterialPageRoute<void>(
                  builder: (_) => DiscoverySearchScreen(
                    repository: DiscoverySearchRepository(fake.transport),
                  ),
                ),
              ),
              child: const Text('Open'),
            ),
          ),
        ),
      ),
    );
    await t.tap(find.text('Open'));
    await t.pumpAndSettle();
    _target(t, find.byType(BackButton));
    for (final chip in find.byType(ChoiceChip).evaluate()) {
      _target(t, find.byWidget(chip.widget));
    }
  });

  for (final action in ['dispose', 'switch', 'send']) {
    testWidgets('Pending timer stops on $action', (t) async {
      final fake = FakeSocialTransport()
        ..enqueueData(_history('OK'))
        ..enqueueHandler((_) async {
          await Future<void>.delayed(const Duration(seconds: 20));
          return http.Response('{}', 200);
        })
        ..enqueueData(_history('PENDING'));
      final c = AssistantController(AssistantRepository(fake.transport));
      final select = c.select('s');
      await t.pump();
      await select;
      final send = c.send('Phở');
      await t.pump();
      await t.pump(const Duration(seconds: 15));
      expect(await send, isFalse);
      if (action == 'dispose') {
        c.dispose();
      } else {
        if (action == 'send') {
          fake.enqueueData({
            'askAssistant': {'sessionId': 's'},
          });
        }
        fake.enqueueData(_history('OK'));
        final next = action == 'send' ? c.send('Cơm') : c.select('other');
        await t.pump();
        await next;
      }
      final count = fake.calls.length;
      await t.pump(const Duration(seconds: 20));
      expect(fake.calls, hasLength(count));
      if (action != 'dispose') c.dispose();
    });
  }

  testWidgets(
    'A history read may complete after the 30 second mutation deadline',
    (t) async {
      final fake = FakeSocialTransport()
        ..enqueueHandler((_) async {
          await Future<void>.delayed(const Duration(seconds: 8));
          return http.Response.bytes(
            utf8.encode(jsonEncode({'data': _history('OK')})),
            200,
          );
        });
      final writes = GraphQLTransport(
        endpoint: fake.transport.endpoint,
        session: fake.session,
        timeout: const Duration(seconds: 35),
        client: MockClient((_) async {
          await Future<void>.delayed(const Duration(seconds: 28));
          return http.Response(
            jsonEncode({
              'data': {
                'askAssistant': {'sessionId': 's'},
              },
            }),
            200,
          );
        }),
      );
      final c = AssistantController(
        AssistantRepository(fake.transport, writes: writes),
      );
      addTearDown(c.dispose);
      final send = c.send('Gợi ý món');
      await t.pump();
      await t.pump(const Duration(seconds: 28));
      expect(fake.calls, hasLength(1));
      await t.pump(const Duration(seconds: 3));
      expect(c.busy, isTrue);
      await t.pump(const Duration(seconds: 5));
      expect(await send, isTrue);
      expect(c.rows.single['status'], 'OK');
      expect(c.error, isNull);
      expect(AssistantRepository.mutationDeadline, const Duration(seconds: 30));
      expect(fake.transport.timeout, const Duration(seconds: 15));
    },
  );
}

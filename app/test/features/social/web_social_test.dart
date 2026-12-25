import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:tomateto/core/failure/app_failure.dart';
import 'package:tomateto/core/result/result.dart';
import 'package:tomateto/features/social/like_button.dart';
import 'package:tomateto/features/social/save_button.dart';
import 'package:tomateto/features/social/post_action.dart';
import 'package:tomateto/features/social/social_controls.dart';
import 'package:tomateto/features/social/social_repository.dart';

import 'fake_social_transport.dart';

void main() {
  test('StateError does not leave a pending value or busy lock', () async {
    final action = PostAction(false);
    addTearDown(action.dispose);
    final failure = await action.write(
      true,
      () async => throw StateError('bad response'),
    );
    expect(failure?.kind, FailureKind.outcomeUnknown);
    expect(action.value, isFalse);
    expect(action.stale, isTrue);
    expect(action.busy, isFalse);
  });

  test('Lost like reads viewer state once and shares the result', () async {
    final fake = FakeSocialTransport()
      ..enqueueNetworkError()
      ..enqueueData({
        'post': {'id': '1', 'isLikedByViewer': true, 'likeCount': 9},
      });
    final repo = SocialRepository(fake.transport);
    LikeController view() => LikeController(
      repository: repo,
      postId: '1',
      initialLiked: false,
      initialLikeCount: 2,
    );
    final a = view(), b = view();
    addTearDown(a.dispose);
    addTearDown(b.dispose);
    expect((await a.setLiked(true))?.kind, FailureKind.outcomeUnknown);
    expect(a.stale, isFalse);
    expect(b.liked, isTrue);
    expect(a.likeCount, 9);
    expect(b.likeCount, 9);
    expect(fake.calls, hasLength(2));
    expect(fake.calls.last.query, contains('ReadPostLike'));
    expect(fake.calls.last.variables, {'id': '1'});
  });

  test('Unknown removal never confirms deletion and reconciles once', () async {
    final fake = FakeSocialTransport()
      ..enqueueData({
        'removeSavedPost': {'saved': true, 'collectionId': 'A'},
      })
      ..enqueueData({
        'savedCollection': {
          'id': 'B',
          'name': 'B',
          'isDefault': false,
          'itemCount': 1,
        },
      });
    final repo = SocialRepository(fake.transport);
    final a = SaveController(
      repository: repo,
      postId: 'p',
      initialSaved: true,
      initialCollectionId: 'A',
    );
    final b = SaveController(repository: repo, postId: 'p', initialSaved: true);
    addTearDown(a.dispose);
    addTearDown(b.dispose);
    final operation = a.removeSaved(collectionId: 'A');
    expect((await b.saveToCollection())?.kind, FailureKind.conflict);
    expect((await operation)?.kind, FailureKind.outcomeUnknown);
    expect(b.collectionId, 'B');
    expect(a.saved, isTrue);
    expect(fake.calls, hasLength(2));
    expect(fake.calls.last.query, contains('savedCollection'));
  });

  testWidgets('Like, save and follow have accessible 48 px targets', (t) async {
    final repo = SocialRepository(FakeSocialTransport().transport);
    final like = LikeController(
      repository: repo,
      postId: '1',
      initialLiked: false,
      initialLikeCount: 0,
    );
    final save = SaveController(
      repository: repo,
      postId: '1',
      initialSaved: false,
    );
    final follow = FollowController(
      'author',
      false,
      setFollow: (_, v) async => Result.success(v),
    );
    addTearDown(like.dispose);
    addTearDown(save.dispose);
    addTearDown(follow.dispose);
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Row(
            children: [
              LikeButton(controller: like),
              SaveButton(controller: save),
              FollowButton(
                controller: follow,
                viewerId: 'user',
                onAuthRequired: () {},
              ),
            ],
          ),
        ),
      ),
    );
    for (final control in [
      find.byKey(const Key('like_button')),
      find.byKey(const Key('save_button')),
      find.byType(FollowButton),
    ]) {
      final size = t.getSize(control);
      expect(size.width, greaterThanOrEqualTo(48));
      expect(size.height, greaterThanOrEqualTo(48));
    }
  });

  test(
    'Two views share one pending like, another session stays isolated',
    () async {
      final fake = FakeSocialTransport();
      final response = Completer<http.Response>();
      fake.enqueueHandler((_) => response.future);
      final repo = SocialRepository(fake.transport);
      LikeController view(SocialRepository source) => LikeController(
        repository: source,
        postId: 'p',
        initialLiked: false,
        initialLikeCount: 7,
      );
      final feed = view(repo);
      final detail = view(repo);
      final other = view(SocialRepository(fake.transport));
      final pending = feed.setLiked(true);
      expect(detail.isSubmitting, isTrue);
      expect(detail.liked, isTrue);
      expect(other.liked, isFalse);
      expect((await detail.setLiked(false))?.kind, FailureKind.conflict);
      feed.dispose();
      response.complete(
        http.Response(
          jsonEncode({
            'data': {
              'setLike': {'postId': 'p', 'liked': true, 'likeCount': 12},
            },
          }),
          200,
        ),
      );
      expect(await pending, isNull);
      expect(detail.likeCount, 12);
      expect(fake.calls, hasLength(1));
      detail.dispose();
      other.dispose();
      expect(repo.likes, isEmpty);
    },
  );

  test(
    'Removing from a collection preserves the other saved membership',
    () async {
      final fake = FakeSocialTransport()
        ..enqueueData({
          'savePost': {'saved': true, 'collectionId': 'two'},
        })
        ..enqueueData({
          'removeSavedPost': {'saved': false, 'collectionId': 'two'},
        })
        ..enqueueData({
          'savedCollection': {
            'id': 'one',
            'name': 'Đã lưu',
            'isDefault': true,
            'itemCount': 1,
          },
        });
      final repo = SocialRepository(fake.transport);
      final feed = SaveController(
        repository: repo,
        postId: 'p',
        initialSaved: false,
      );
      final detail = SaveController(
        repository: repo,
        postId: 'p',
        initialSaved: false,
      );
      addTearDown(feed.dispose);
      addTearDown(detail.dispose);
      expect(await feed.saveToCollection(collectionId: 'two'), isNull);
      expect(detail.collectionId, 'two');
      expect(await detail.removeSaved(collectionId: 'two'), isNull);
      expect(feed.saved, isTrue);
      expect(feed.collectionId, 'one');
      expect(fake.calls[1].variables['collectionId'], 'two');
      expect(fake.calls.last.query, contains('savedCollection'));
    },
  );

  test('A failed save never confirms success', () async {
    final fake = FakeSocialTransport()..enqueueGraphQLError('NOT_AVAILABLE');
    final button = SaveController(
      repository: SocialRepository(fake.transport),
      postId: '1',
      initialSaved: false,
    );
    addTearDown(button.dispose);
    expect((await button.saveToCollection())?.kind, FailureKind.notAvailable);
    expect(button.saved, isFalse);
    expect(button.isSubmitting, isFalse);
  });

  testWidgets(
    'Follow hides self, sends guests to login and rolls back a rejected change',
    (t) async {
      int requests = 0, logins = 0;
      final controller = FollowController(
        'a',
        false,
        setFollow: (author, target) async {
          requests++;
          expect(author, 'a');
          if (requests == 2) {
            return Result.failed(AppFailure(FailureKind.forbidden));
          }
          return Result.success(target);
        },
      );
      addTearDown(controller.dispose);
      Future<void> open(String? id) => t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: FollowButton(
              controller: controller,
              viewerId: id,
              onAuthRequired: () {
                logins++;
              },
            ),
          ),
        ),
      );
      await open('a');
      expect(find.text('Theo dõi'), findsNothing);
      await open(null);
      await t.tap(find.text('Theo dõi'));
      expect(logins, 1);
      expect(requests, 0);
      await open('b');
      await t.tap(find.text('Theo dõi'));
      await t.pumpAndSettle();
      await t.tap(find.text('Bỏ theo dõi'));
      await t.pumpAndSettle();
      expect(controller.value, isTrue);
      expect(requests, 2);
      expect(find.textContaining('Chưa cập nhật'), findsOneWidget);
    },
  );

  testWidgets('Report keeps the reason and respects server retry time', (
    t,
  ) async {
    int calls = 0;
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () => showDialog<bool>(
                context: context,
                builder: (_) => ReportDialog(
                  postId: '42',
                  reasons: const {'test': 'Lý do mẫu'},
                  send: (id, reason) async {
                    expect(id, '42');
                    expect(reason, 'test');
                    calls++;
                    return Result.failed(
                      AppFailure(
                        FailureKind.rateLimited,
                        retryAfterSeconds: 20,
                      ),
                    );
                  },
                ),
              ),
              child: const Text('Mở'),
            ),
          ),
        ),
      ),
    );
    await t.tap(find.text('Mở'));
    await t.pumpAndSettle();
    await t.tap(find.byType(DropdownButtonFormField<String>));
    await t.pumpAndSettle();
    await t.tap(find.text('Lý do mẫu').last);
    await t.pumpAndSettle();
    await t.tap(find.text('Xác nhận gửi'));
    await t.pumpAndSettle();
    expect(find.textContaining('20 giây'), findsOneWidget);
    expect(find.text('Lý do mẫu'), findsOneWidget);
    await t.tap(find.text('Xác nhận gửi'));
    await t.pump();
    expect(calls, 1);
    await t.tap(find.text('Hủy'));
    await t.pumpAndSettle();
    expect(find.byType(ReportDialog), findsNothing);
  });
}

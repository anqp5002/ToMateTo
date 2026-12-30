import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/features/notifications/notification_screen.dart';

import '../social/fake_social_transport.dart';

class _Inbox implements NotificationInbox {
  bool reject = false;
  @override
  Future<NoticePage> page(String? after) async => (
    items: [
      (
        id: after ?? 'first',
        title: after == null ? 'Đã thích bài' : 'Theo dõi mới',
        time: 'Hôm nay',
        read: after == null,
        target: after == null
            ? NotificationTarget.post
            : NotificationTarget.profile,
        targetId: after ?? '1',
      ),
    ],
    next: after == null ? '2' : null,
  );
  @override
  Future<int> markRead(String id) async {
    if (reject) throw Exception();
    return 1;
  }

  @override
  Future<int> markAllRead() async => 0;
}

class _SlowInbox extends _Inbox {
  int calls = 0;
  final pending = Completer<NoticePage>();
  @override
  Future<NoticePage> page(String? after) {
    calls++;
    if (after == null) return super.page(after);
    return pending.future;
  }
}

void main() {
  testWidgets('Web bell opens an anchored dropdown with the real count', (
    t,
  ) async {
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = const Size(390, 760);
    addTearDown(t.view.resetDevicePixelRatio);
    addTearDown(t.view.resetPhysicalSize);
    final fake = FakeSocialTransport()
      ..enqueueData({'unreadNotificationCount': 3});
    var opened = false;
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          appBar: AppBar(
            actions: [
              NotificationDropdown(
                api: fake.transport,
                onViewAll: () => opened = true,
              ),
            ],
          ),
          body: const Text('Bảng tin'),
        ),
      ),
    );

    final bell = find.byTooltip('Thông báo');
    await t.tap(bell);
    await t.pumpAndSettle();
    final unread = find.text('3 thông báo chưa đọc.');
    expect(unread, findsOneWidget);
    expect(t.getTopLeft(unread).dy, greaterThan(t.getBottomLeft(bell).dy));
    expect(t.getTopRight(unread).dx, lessThan(390));
    expect(find.text('Bảng tin'), findsOneWidget);

    await t.tap(find.text('Chưa đọc'));
    await t.pumpAndSettle();
    expect(
      t
          .widget<ChoiceChip>(find.widgetWithText(ChoiceChip, 'Chưa đọc'))
          .selected,
      isTrue,
    );
    await t.tap(find.text('Xem tất cả'));
    await t.pumpAndSettle();
    expect(opened, isTrue);
    expect(unread, findsNothing);
  });
  testWidgets(
    'Notifications route post and profile IDs once and retain the list on failure',
    (t) async {
      final fake = FakeSocialTransport()
        ..enqueueData({'unreadNotificationCount': 1});
      final model = NotificationController(fake.transport, inbox: _Inbox());
      addTearDown(model.dispose);
      final opened = <(NotificationTarget, String)>[];
      final pending = Completer<bool>();
      await t.pumpWidget(
        MaterialApp(
          home: NotificationScreen(
            api: fake.transport,
            controller: model,
            onOpen: (target, id) async {
              opened.add((target, id));
              if (target == NotificationTarget.post) return pending.future;
              if (opened.length == 2) throw TimeoutException('offline');
              return false;
            },
          ),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Tải thêm'));
      await t.pumpAndSettle();
      await t.tap(find.text('Đã thích bài'));
      await t.tap(find.text('Đã thích bài'));
      expect(opened, [(NotificationTarget.post, '1')]);
      pending.complete(true);
      await t.pumpAndSettle();
      await t.tap(find.text('Theo dõi mới'));
      await t.pumpAndSettle();
      expect(opened.last, (NotificationTarget.profile, '2'));
      expect(
        find.text('Chưa mở được nội dung. Vui lòng thử lại.'),
        findsOneWidget,
      );
      await t.pump(const Duration(seconds: 5));
      await t.pumpAndSettle();
      await t.tap(find.text('Theo dõi mới'));
      await t.pumpAndSettle();
      expect(opened, [
        (NotificationTarget.post, '1'),
        (NotificationTarget.profile, '2'),
        (NotificationTarget.profile, '2'),
      ]);
      expect(find.text('Nội dung không còn khả dụng.'), findsOneWidget);
      expect(find.text('Đã thích bài'), findsOneWidget);
    },
  );

  test('Empty page stops fetching, dispose clears the history', () async {
    final fake = FakeSocialTransport()
      ..enqueueData({'unreadNotificationCount': 1});
    final inbox = _SlowInbox();
    final c = NotificationController(fake.transport, inbox: inbox);
    await c.load();
    inbox.pending.complete((items: <Notice>[], next: 'more'));
    await c.load(more: true);
    await c.load(more: true);
    expect(inbox.calls, 2);
    expect(c.next, isNull);
    expect(c.items, hasLength(1));
    c.dispose();
    expect(c.items, isEmpty);
  });
  test('Concurrent taps share a load and repeated cursor ends pagination without losing the last row', () async {
    final fake = FakeSocialTransport()
      ..enqueueData({'unreadNotificationCount': 1});
    final inbox = _SlowInbox();
    final c = NotificationController(fake.transport, inbox: inbox);
    addTearDown(c.dispose);
    await Future.wait([c.load(), c.load()]);
    final more = c.load(more: true);
    await c.load(more: true);
    expect(inbox.calls, 2);
    final page = await _Inbox().page('2');
    inbox.pending.complete((items: page.items, next: '2'));
    await more;
    await c.load(more: true);
    expect(c.next, isNull);
    expect(c.items, hasLength(2));
    expect(c.error, isNull);
    expect(c.busy, isFalse);
    expect(inbox.calls, 2);
  });
  testWidgets(
    'Switching account replaces the inbox without disposing the shared bell controller',
    (t) async {
      final first = FakeSocialTransport()
        ..enqueueData({'unreadNotificationCount': 3});
      final second = FakeSocialTransport()
        ..enqueueData({'unreadNotificationCount': 0});
      final previous = NotificationController(first.transport, inbox: _Inbox());
      addTearDown(previous.dispose);
      await t.pumpWidget(
        MaterialApp(
          home: NotificationScreen(api: first.transport, controller: previous),
        ),
      );
      await t.pumpAndSettle();
      expect(find.text('Đã thích bài'), findsOneWidget);
      await t.pumpWidget(
        MaterialApp(home: NotificationScreen(api: second.transport)),
      );
      await t.pumpAndSettle();
      expect(find.text('Đã thích bài'), findsNothing);
      expect(find.text('Bạn đã đọc hết thông báo.'), findsOneWidget);
      await previous.mark();
      expect(previous.unread, 0);
    },
  );

  test('Marking a notice preserves confirmed count on failure and updates all pages on success', () async {
    final fake = FakeSocialTransport()
      ..enqueueData({'unreadNotificationCount': 2});
    final inbox = _Inbox()..reject = true;
    final model = NotificationController(fake.transport, inbox: inbox);
    addTearDown(model.dispose);
    await model.load();
    await model.load(more: true);
    expect(model.items, hasLength(2));
    await model.mark('2');
    expect(model.error, isNotNull);
    expect(model.unread, 2);
    expect(model.items.last.read, isFalse);
    inbox.reject = false;
    await model.mark('2');
    expect(model.unread, 1);
    expect(model.items.last.read, isTrue);
    await model.mark();
    expect(model.unread, 0);
    expect(model.items.every((n) => n.read), isTrue);
  });

  testWidgets('Zero unread keeps history and handles a missing target', (
    t,
  ) async {
    final fake = FakeSocialTransport()
      ..enqueueData({'unreadNotificationCount': 0});
    final model = NotificationController(fake.transport, inbox: _Inbox());
    addTearDown(model.dispose);
    await t.pumpWidget(
      MaterialApp(
        home: NotificationScreen(
          api: fake.transport,
          controller: model,
          onOpen: (target, id) async {
            expect(target, NotificationTarget.post);
            expect(id, '1');
            return false;
          },
        ),
      ),
    );
    await t.pumpAndSettle();
    expect(find.text('Bạn đã đọc hết thông báo.'), findsOneWidget);
    await t.tap(find.text('Đã thích bài'));
    await t.pumpAndSettle();
    expect(find.text('Nội dung không còn khả dụng.'), findsOneWidget);
  });
}

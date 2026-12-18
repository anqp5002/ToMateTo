import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/features/discovery/explore.dart';

import 'features/social/fake_social_transport.dart';

import 'package:tomateto/features/discovery/search_screen.dart';
import 'package:tomateto/features/discovery/search_repository.dart';

void main() {
  testWidgets('Guest must sign in before assistant or notification', (t) async {
    final fake = FakeSocialTransport(initialToken: null);
    int logins = 0;
    await t.pumpWidget(
      MaterialApp(
        home: Explore(
          transport: fake.transport,
          loggedIn: false,
          login: () {
            logins++;
          },
        ),
      ),
    );
    for (final label in ['Trợ lý món ăn', 'Thông báo']) {
      await t.tap(find.text(label));
      await t.pumpAndSettle();
    }
    expect(logins, 2);
    expect(fake.calls, isEmpty);
  });
  testWidgets('Explore reads all five sections via GraphQL', (t) async {
    final fake = FakeSocialTransport();
    await t.pumpWidget(
      MaterialApp(
        home: Explore(transport: fake.transport, loggedIn: true, login: () {}),
      ),
    );
    Future<void> check(
      String title,
      Map<String, Object?> data,
      String expected,
    ) async {
      fake.enqueueData(data);
      await t.tap(find.text(title));
      await t.pumpAndSettle();
      expect(find.text(expected), findsOneWidget);
      await t.pageBack();
      await t.pumpAndSettle();
    }

    await check('Xu hướng', {
      'trending': {
        'edges': [
          {
            'node': {'name': 'Bún'},
          },
        ],
      },
    }, 'Bún');
    await check('Quán gần đây', {
      'nearbyPlaces': {
        'places': [
          {'name': 'Quán A', 'distanceMeters': 30},
        ],
      },
    }, 'Quán A');
    await check('Hôm nay ăn gì?', {
      'randomDish': {
        'dish': {'name': 'Phở'},
      },
    }, 'Phở');
    await check('Thông báo', {
      'unreadNotificationCount': 3,
    }, 'Bạn có 3 thông báo chưa đọc.');
    await check('Trợ lý món ăn', {
      'assistantSessions': {'edges': []},
    }, 'Chưa có tin nhắn.');
    expect(fake.calls.length, 5);
  });

  testWidgets('Tìm món rồi mở chi tiết đúng bài theo ID', (t) async {
    final fake = FakeSocialTransport();
    String? opened;
    fake.enqueueData({
      'search': {
        'edges': [
          {
            'node': {
              'dish': {'name': 'Phở'},
            },
          },
        ],
      },
    });
    await t.pumpWidget(
      MaterialApp(
        home: DiscoverySearchScreen(
          repository: DiscoverySearchRepository(fake.transport),
          onOpenPost: (id) => opened = id,
        ),
      ),
    );
    await t.enterText(find.byType(TextField), 'Phở');
    await t.tap(find.byTooltip('Tìm ngay'));
    await t.pumpAndSettle();
    fake.enqueueData({
      'search': {
        'edges': [
          {
            'node': {
              'post': {'id': '42', 'dishName': 'Phở bò'},
            },
          },
        ],
      },
    });
    await t.tap(find.widgetWithText(ListTile, 'Phở'));
    await t.pumpAndSettle();
    expect(fake.calls.last.variables, {'query': 'Phở', 'type': 'POST'});
    await t.tap(find.text('Phở bò'));
    await t.pumpAndSettle();
    expect(opened, '42');
  });
  testWidgets('Thử lại dùng ID phản hồi rồi mở bản nháp, không tự đăng', (
    t,
  ) async {
    final fake = FakeSocialTransport();
    String? dish;
    fake.enqueueData({
      'assistantSessions': {
        'edges': [
          {
            'node': {'id': '7', 'createdAt': '2026'},
          },
        ],
      },
    });
    await t.pumpWidget(
      MaterialApp(
        home: Explore(
          transport: fake.transport,
          loggedIn: true,
          login: () {},
          onDraft: (data) => dish = data['dishName'] as String,
        ),
      ),
    );
    await t.tap(find.text('Trợ lý món ăn'));
    await t.pumpAndSettle();
    void history(String status) {
      fake.enqueueData({
        'assistantHistory': {
          'edges': [
            {
              'node': {
                'role': 'assistant',
                'id': '9',
                'status': status,
                'content': 'Phở',
                if (status == 'OK') 'draft': {'dishName': 'Phở'},
              },
            },
            {
              'node': {
                'role': 'user',
                'id': '8',
                'status': 'OK',
                'content': 'Ăn gì?',
              },
            },
          ],
        },
      });
    }

    history('FAILED');
    await t.tap(find.text('Hội thoại #7'));
    await t.pumpAndSettle();
    expect(find.byTooltip('Dùng bản nháp'), findsNothing);
    fake.enqueueData({
      'retryAssistant': {'sessionId': '7'},
    });
    history('OK');
    await t.tap(find.byTooltip('Thử lại phản hồi'));
    await t.pumpAndSettle();
    expect(fake.calls[2].variables, {'id': '9'});
    expect(fake.calls[2].query, contains('retryAssistant'));
    fake.enqueueData({
      'useAssistantDraft': {'dishName': 'Phở'},
    });
    await t.tap(find.byTooltip('Dùng bản nháp'));
    await t.pumpAndSettle();
    expect(dish, 'Phở');
    expect(fake.calls.last.variables, {'id': '9'});
    expect(fake.calls.length, 5);
  });
  testWidgets('Không còn thông báo chưa đọc', (t) async {
    final fake = FakeSocialTransport()
      ..enqueueData({'unreadNotificationCount': 0});
    await t.pumpWidget(
      MaterialApp(
        home: Explore(transport: fake.transport, loggedIn: true, login: () {}),
      ),
    );
    await t.tap(find.text('Thông báo'));
    await t.pumpAndSettle();
    expect(find.text('Bạn đã đọc hết thông báo.'), findsOneWidget);
  });

  testWidgets('Thông báo có thể tải lại sau khi mất dịch vụ', (t) async {
    final fake = FakeSocialTransport()
      ..enqueueGraphQLError('INTEGRATION_UNAVAILABLE')
      ..enqueueData({'unreadNotificationCount': 2});
    await t.pumpWidget(
      MaterialApp(
        home: Explore(transport: fake.transport, loggedIn: true, login: () {}),
      ),
    );
    await t.tap(find.text('Thông báo'));
    await t.pumpAndSettle();
    expect(find.text('Bạn đã đọc hết thông báo.'), findsNothing);
    await t.tap(find.byTooltip('Tải lại'));
    await t.pumpAndSettle();
    expect(find.text('Bạn có 2 thông báo chưa đọc.'), findsOneWidget);
    expect(fake.calls.length, 2);
  });
  testWidgets('Đổi từ khóa không giữ lại kết quả cũ', (t) async {
    final fake = FakeSocialTransport()
      ..enqueueData({
        'search': {
          'edges': [
            {
              'node': {
                'dish': {'name': 'Phở bò'},
              },
            },
          ],
        },
      });
    await t.pumpWidget(
      MaterialApp(
        home: DiscoverySearchScreen(
          repository: DiscoverySearchRepository(fake.transport),
          initialQuery: 'phở',
        ),
      ),
    );
    await t.pumpAndSettle();
    expect(find.text('Phở bò'), findsOneWidget);
    await t.enterText(find.byType(TextField), 'b');
    await t.tap(find.byTooltip('Tìm ngay'));
    await t.pumpAndSettle();
    expect(find.text('Phở bò'), findsNothing);
    expect(find.text('Dịch vụ tìm kiếm cần ít nhất 2 ký tự.'), findsOneWidget);
    expect(fake.calls.length, 1);
  });
}

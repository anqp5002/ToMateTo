import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/profile/profile_controller.dart';
import 'package:tomateto/features/profile/profile_repository.dart';
import 'package:tomateto/features/profile/profile_screen.dart';

void main() {
  Future<void> render(WidgetTester tester, {required bool owner}) async {
    final client = MockClient((request) async {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      final query = body['query'] as String;
      final data = query.contains('profilePosts')
          ? {
              'profilePosts': {
                'edges': [],
                'pageInfo': {'endCursor': null, 'hasNextPage': false},
              },
            }
          : {
              'profile': {
                'id': '1',
                'username': 'user',
                'displayName': null,
                'bio': null,
                'avatarUrl': null,
                'visibleFields': [],
                'postCount': 0,
                'followerCount': 0,
                'followingCount': 0,
                'isFollowing': false,
              },
            };
      return http.Response(jsonEncode({'data': data}), 200);
    });
    final transport = GraphQLTransport(
      endpoint: Uri.parse('https://example.test/graphql'),
      client: client,
      session: MemorySessionStore(),
    );
    final controller = ProfileController(
      ProfileRepository(transport),
      userId: '1',
    );
    await tester.pumpWidget(
      MaterialApp(
        home: ProfileScreen(controller: controller, isOwner: owner),
      ),
    );
    await tester.pumpAndSettle();
    addTearDown(() {
      controller.dispose();
      client.close();
    });
  }

  testWidgets('TC-FE-1401 người lạ thấy Theo dõi', (tester) async {
    await render(tester, owner: false);
    expect(find.text('Theo dõi'), findsOneWidget);
    expect(find.text('Sửa hồ sơ'), findsNothing);
    expect(find.text('Chưa đặt tên'), findsOneWidget);
    expect(find.text('Đã lưu'), findsNothing);
  });

  testWidgets('TC-FE-1401 chủ thấy Sửa hồ sơ', (tester) async {
    await render(tester, owner: true);
    expect(find.text('Sửa hồ sơ'), findsOneWidget);
    expect(find.text('Theo dõi'), findsNothing);
    expect(find.text('Đã lưu'), findsOneWidget);
  });

  testWidgets('NOT_FOUND có thông báo và thử lại', (tester) async {
    var calls = 0;
    final client = MockClient((request) async {
      calls++;
      return http.Response(
        jsonEncode({
          'errors': [
            {
              'message': 'missing',
              'extensions': {'code': 'NOT_FOUND'},
            },
          ],
        }),
        200,
      );
    });
    final transport = GraphQLTransport(
      endpoint: Uri.parse('https://example.test'),
      client: client,
      session: MemorySessionStore(),
    );
    final controller = ProfileController(
      ProfileRepository(transport),
      userId: '1',
    );
    await tester.pumpWidget(
      MaterialApp(home: ProfileScreen(controller: controller, isOwner: false)),
    );
    await tester.pumpAndSettle();
    expect(find.text('Nội dung này không còn khả dụng.'), findsOneWidget);
    await tester.tap(find.text('Thử lại'));
    await tester.pumpAndSettle();
    expect(calls, 2);
    await tester.pumpWidget(const SizedBox());
    controller.dispose();
    client.close();
  });
}

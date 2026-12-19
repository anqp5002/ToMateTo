import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/content/compose_screen.dart';
import 'package:tomateto/features/content/feed_screen.dart';
import 'package:tomateto/repositories/content_repository.dart';

void main() {
  late List<Map<String, dynamic>> calls;
  late int rejected;
  GraphQLContentRepository setup({
    bool guest = false,
    int count = 1,
    bool failCheck = false,
  }) {
    rejected = 0;
    calls = [];
    final store = MemorySessionStore();
    if (!guest) store.setToken('local-fixture');
    final endpoint = Uri.parse('https://example.test/graphql');
    final client = MockClient((req) async {
      final body = jsonDecode(req.body) as Map<String, dynamic>;
      calls.add(body);
      if (guest) {
        expect(req.headers.containsKey('Authorization'), false);
      }
      if (!failCheck && (body['query'] as String).contains('myPosts')) {
        return http.Response(
          jsonEncode({
            'data': {
              'myPosts': {
                'edges': [
                  {
                    'node': {
                      'id': '17',
                      'dishName': 'Bun QA01',
                      'likeCount': 0,
                      'author': {'id': '7'},
                      'images': [],
                    },
                  },
                ],
                'pageInfo': {'hasNextPage': false},
              },
            },
          }),
          200,
        );
      }
      if (body['variables']['mode'] == 'LATEST') {
        return http.Response(
          jsonEncode({
            'data': {
              'feed': {
                'edges': List.generate(
                  count,
                  (i) => {
                    'node': {
                      'id': '$i',
                      'dishName': 'LATEST $i',
                      'likeCount': 0,
                      'author': {'id': '7', 'displayName': 'A'},
                      'images': [],
                      'createdAt': '2026-12-18T00:00:00Z',
                    },
                  },
                ),
                'pageInfo': {'hasNextPage': false, 'endCursor': null},
              },
            },
          }),
          200,
        );
      }
      return http.Response(
        jsonEncode({
          'data': null,
          'errors': [
            {
              'message': 'QA',
              'extensions': {
                'code': guest ? 'UNAUTHENTICATED' : 'INTEGRATION_UNAVAILABLE',
              },
            },
          ],
        }),
        200,
      );
    });
    return GraphQLContentRepository(
      transport: GraphQLTransport(
        endpoint: endpoint,
        client: client,
        session: store,
        onSessionRejected: (_) async {
          rejected++;
        },
      ),
      client: client,
      session: store,
      baseUri: endpoint,
    );
  }

  for (final failCheck in [false, true]) {
    testWidgets(
      '#86 no duplicate after unavailable, lookup failed=$failCheck',
      (t) async {
        final repo = setup(failCheck: failCheck);
        await t.pumpWidget(MaterialApp(home: ComposeScreen(gateway: repo)));
        await t.enterText(find.byType(TextField).first, 'Bun QA01');
        Future<void> press(String text) async {
          await t.pumpAndSettle();
          await t.drag(
            find.byType(SingleChildScrollView).first,
            const Offset(0, -900),
          );
          await t.pumpAndSettle();
          await t.tap(find.text(text));
          await t.pumpAndSettle();
        }

        await press('Đăng bài');
        expect(calls.length, 2);
        expect(calls.first['query'], contains('createPost'));
        expect(calls.last['query'], contains('myPosts'));
        expect(find.text('Thử lại'), findsNothing);
        expect(find.text('Bun QA01'), findsOneWidget);
        if (failCheck) {
          expect(
            find.textContaining('Chưa tải được bài viết của bạn'),
            findsOneWidget,
          );
        } else {
          expect(find.text('Xem bài Bun QA01 (#17)'), findsOneWidget);
        }
        await press('Đăng bài');
        expect(calls.length, 2);
        await press('Kiểm tra lại');
        expect(calls.length, 3);
        expect(calls.last['query'], contains('myPosts'));
        await press('Đăng lại…');
        expect(find.text('Vẫn đăng lại'), findsOneWidget);
        await t.tap(find.text('Quay lại'));
        await t.pumpAndSettle();
        expect(calls.length, 3);
        expect(find.text('Bun QA01'), findsOneWidget);
      },
    );
  }
  for (final count in [0, 10]) {
    testWidgets('#88 guest sees trending error above $count posts', (t) async {
      final repo = setup(guest: true, count: count);
      await t.pumpWidget(MaterialApp(home: ContentHome(gateway: repo)));
      await t.pumpAndSettle();
      await t.tap(find.text('Đang nổi'));
      await t.pumpAndSettle();
      expect(calls.last['variables']['mode'], 'TRENDING');
      expect(rejected, 0);
      final error = find.textContaining('Chưa tải được bài viết đang nổi.');
      expect(error.hitTestable(), findsOneWidget);
      if (count > 0) {
        expect(find.text('LATEST 0'), findsOneWidget);
        expect(
          t.getTopLeft(error).dy,
          lessThan(t.getTopLeft(find.text('LATEST 0')).dy),
        );
      }
      await t.tap(error);
      await t.pumpAndSettle();
      expect(calls.map((x) => x['variables']['mode']).toList(), [
        'LATEST',
        'TRENDING',
        'TRENDING',
      ]);
      expect(rejected, 0);
      await t.tap(find.text('Mới nhất'));
      await t.pumpAndSettle();
      expect(calls.last['variables']['mode'], 'LATEST');
      expect(error, findsNothing);
    });
  }
}

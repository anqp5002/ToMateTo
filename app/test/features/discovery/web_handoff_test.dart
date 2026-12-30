import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/navigation/app_router.dart';
import 'package:tomateto/core/navigation/navigation_context.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/auth/session_controller.dart';
import 'package:tomateto/features/content/compose_screen.dart';
import 'package:tomateto/features/discovery/search_screen.dart';
import 'package:tomateto/features/discovery/search_repository.dart';
import 'package:tomateto/features/web/web_content.dart';
import 'package:tomateto/repositories/content_repository.dart';

import '../social/fake_social_transport.dart';

const _empty = {
  'edges': <Object>[],
  'pageInfo': {'hasNextPage': false, 'endCursor': null},
};

void main() {
  testWidgets(
    'Short search stays local, including a decomposed Vietnamese letter',
    (t) async {
      final fake = FakeSocialTransport()..enqueueData({'search': _empty});
      await t.pumpWidget(
        MaterialApp(
          home: DiscoverySearchScreen(
            repository: DiscoverySearchRepository(fake.transport),
          ),
        ),
      );
      for (final input in [' B ', 'o\u031b\u0301', '  ']) {
        await t.enterText(find.byType(TextField), input);
        await t.tap(find.byTooltip('Tìm ngay'));
        await t.pumpAndSettle();
        expect(find.textContaining('ít nhất 2 ký tự'), findsOneWidget);
        expect(fake.calls, isEmpty);
      }
      await t.enterText(find.byType(TextField), ' Bò ');
      await t.tap(find.byTooltip('Tìm ngay'));
      await t.pumpAndSettle();
      expect(fake.calls.single.variables['query'], 'Bò');
    },
  );

  testWidgets('Nearby opens restaurant matches and never posts by venue name', (
    t,
  ) async {
    final search = <Map<String, dynamic>>[];
    final router = await _start(t, '/nearby', (query, v) async {
      if (query.contains('nearbyPlaces(')) {
        return {
          'nearbyPlaces': {
            'usedDefaultLocation': true,
            'places': [
              {'id': '1', 'name': 'Quán An', 'distanceMeters': 150},
            ],
          },
        };
      }
      if (query.contains('DiscoverySearch')) {
        search.add(v);
        return {
          'search': {
            'edges': [
              for (final address in ['Đường A', 'Đường B'])
                {
                  'node': {
                    'restaurant': {'name': 'Quán An', 'address': address},
                  },
                },
            ],
          },
        };
      }
      throw StateError('Unexpected request');
    });
    await t.tap(find.text('Quán An'));
    await t.pumpAndSettle();
    final location = router.routeInformationProvider.value.uri;
    expect(location.path, '/search');
    expect(location.queryParameters, {'q': 'Quán An', 'type': 'RESTAURANT'});
    expect(search, [
      {'query': 'Quán An', 'type': 'RESTAURANT'},
    ]);
    expect(find.text('Quán ăn · Đường A'), findsOneWidget);
    expect(find.text('Quán ăn · Đường B'), findsOneWidget);
    await t.tap(find.text('Quán ăn · Đường A'));
    await t.pumpAndSettle();
    expect(search, hasLength(1));
    await t.tap(find.byTooltip('Quay lại'));
    await t.pumpAndSettle();
    expect(find.text('Quán gần đây'), findsOneWidget);
  });

  testWidgets(
    'Assistant reads the reply, opens a draft and discards without posting',
    (t) async {
      final calls = <String>[];
      final router = await _start(t, '/assistant', (q, v) async {
        if (q.contains('assistantSessions(')) {
          calls.add('sessions');
          return {'assistantSessions': _empty};
        }
        if (q.contains('askAssistant(')) {
          calls.add('ask');
          await Future<void>.delayed(const Duration(seconds: 20));
          return {
            'askAssistant': {
              'sessionId': '42',
              'message': {'id': '77', 'status': 'OK', 'content': 'Gợi ý'},
            },
          };
        }
        if (q.contains('assistantHistory(')) {
          calls.add('history:${v['id']}');
          return {
            'assistantHistory': {
              ..._empty,
              'edges': [
                {
                  'node': {
                    'id': '77',
                    'role': 'assistant',
                    'status': 'OK',
                    'content': 'Gợi ý',
                    'draft': {'dishName': 'Phở bò'},
                  },
                },
              ],
            },
          };
        }
        if (q.contains('useAssistantDraft(')) {
          calls.add('draft:${v['id']}');
          return {
            'useAssistantDraft': {
              'dishName': 'Phở bò',
              'caption': 'Đậm vị',
              'restaurantName': 'Quán An',
              'recipe': {
                'ingredients': ['Bò', 'Bánh phở'],
                'instructions': ['Nấu nước dùng'],
              },
            },
          };
        }
        calls.add('unexpected');
        throw StateError('Unexpected request');
      });
      await t.enterText(find.byType(TextField), 'Gợi ý bài đăng');
      await t.tap(find.byTooltip('Gửi câu hỏi'));
      await t.pump();
      await t.pump(const Duration(seconds: 20));
      await t.pumpAndSettle();
      expect(calls, ['sessions', 'ask', 'history:42']);
      await t.tap(find.text('Dùng để tạo bài'));
      await t.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/posts/new');
      final fields = t.widget<PostFormFields>(find.byType(PostFormFields));
      expect(fields.dishNameController.text, 'Phở bò');
      expect(fields.captionController.text, 'Đậm vị');
      expect(fields.restaurantController.text, 'Quán An');
      expect(fields.ingredientsController.text, 'Bò\nBánh phở');
      expect(fields.stepsController.text, 'Nấu nước dùng');
      await t.tap(find.byTooltip('Quay lại'));
      await t.pumpAndSettle();
      await t.tap(find.text('Tiếp tục soạn'));
      await t.pumpAndSettle();
      expect(
        t
            .widget<PostFormFields>(find.byType(PostFormFields))
            .dishNameController
            .text,
        'Phở bò',
      );
      await t.tap(find.byTooltip('Quay lại'));
      await t.pumpAndSettle();
      await t.tap(find.text('Bỏ bản nháp'));
      await t.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/assistant');
      expect(find.text('Hội thoại #42'), findsOneWidget);
      expect(calls, ['sessions', 'ask', 'history:42', 'draft:77']);
    },
  );
}

Future<GoRouter> _start(
  WidgetTester t,
  String location,
  Future<Map<String, Object?>> Function(String, Map<String, dynamic>) answer,
) async {
  final client = MockClient((request) async {
    final body = jsonDecode(request.body) as Map<String, dynamic>;
    final q = body['query'] as String;
    final data = q.contains('feed(')
        ? {'feed': _empty}
        : await answer(q, body['variables'] as Map<String, dynamic>? ?? {});
    return http.Response.bytes(utf8.encode(jsonEncode({'data': data})), 200);
  });
  final store = MemorySessionStore();
  final endpoint = Uri.parse('https://example.test/graphql');
  GraphQLTransport transport(int seconds) => GraphQLTransport(
    endpoint: endpoint,
    client: client,
    session: store,
    timeout: Duration(seconds: seconds),
  );
  final api = transport(15);
  final session = SessionController(api, store);
  if (location == '/assistant') {
    await t.runAsync(() async {
      await store.setSession(
        SessionSnapshot(
          '1',
          'test-session',
          'Minh',
          DateTime.now().add(const Duration(minutes: 10)),
        ),
      );
      await session.restore();
    });
  }
  final original = GoRouter.optionURLReflectsImperativeAPIs;
  GoRouter.optionURLReflectsImperativeAPIs = true;
  final router = buildAppRouter(
    home: (_) => const SizedBox.shrink(),
    navigation: NavigationContext(),
    webContent: WebContent(
      gateway: GraphQLContentRepository(
        transport: api,
        client: client,
        session: store,
        baseUri: endpoint,
      ),
      transport: api,
      assistantTransport: transport(30),
      session: session,
      logout: (_) async {},
    ).routes,
  );
  addTearDown(() {
    GoRouter.optionURLReflectsImperativeAPIs = original;
    router.dispose();
    session.dispose();
    client.close();
  });
  router.go(location);
  await t.pumpWidget(MaterialApp.router(routerConfig: router));
  await t.pumpAndSettle();
  return router;
}

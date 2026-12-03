import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/core/transport/transport_response.dart';
import 'package:tomateto/features/assistant/assistant_controller.dart';
import 'package:tomateto/features/assistant/assistant_repository.dart';
import 'package:tomateto/features/assistant/assistant_screen.dart';
import 'package:tomateto/features/discovery/discovery_api.dart';
import 'package:tomateto/features/discovery/discovery_screens.dart';

GraphQLTransport _transport(MockClient client, {bool authenticated = false}) {
  final session = MemorySessionStore();
  if (authenticated) session.setToken('test-session');
  return GraphQLTransport(
    endpoint: Uri.parse('https://example.invalid/graphql'),
    client: client,
    session: session,
  );
}

http.Response _graphql(JsonMap data) =>
    http.Response.bytes(utf8.encode(jsonEncode({'data': data})), 200);

void main() {
  testWidgets('Quán gần gửi null khi người dùng không cấp vị trí', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(360, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final sent = <Object?>[];
    final client = MockClient((request) async {
      final body = jsonDecode(request.body) as JsonMap;
      sent.add((body['variables'] as JsonMap)['location']);
      return _graphql({
        'nearbyPlaces': {'usedDefaultLocation': true, 'places': <Object?>[]},
      });
    });
    addTearDown(client.close);
    await tester.pumpWidget(
      MaterialApp(
        home: NearbyPlacesScreen(
          api: DiscoveryApi(_transport(client)),
          locate: () async => null,
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Dùng vị trí của tôi'));
    await tester.pumpAndSettle();
    expect(sent, [null, null]);
    expect(
      find.text('Đang hiển thị quán quanh trung tâm Hà Nội.'),
      findsOneWidget,
    );
    expect(find.text('Không tìm thấy quán trong 5 km.'), findsOneWidget);
  });

  testWidgets('Quay món hiển thị kết quả rỗng và quay lại được', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(360, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    var requests = 0;
    final client = MockClient((request) async {
      requests++;
      return _graphql({
        'randomDish': requests == 1
            ? {'state': 'EMPTY', 'dish': null, 'reason': null}
            : {
                'state': 'READY',
                'dish': {'name': 'Phở bò'},
                'reason': 'Món gợi ý từ danh mục',
              },
      });
    });
    addTearDown(client.close);
    await tester.pumpWidget(
      MaterialApp(
        home: RandomDishScreen(api: DiscoveryApi(_transport(client))),
      ),
    );
    final spin = find.widgetWithText(FilledButton, 'Quay món');
    await tester.tap(spin);
    await tester.pumpAndSettle();
    expect(find.text('Chưa có món phù hợp.'), findsOneWidget);
    await tester.tap(spin);
    await tester.pumpAndSettle();
    expect(find.text('Phở bò'), findsOneWidget);
    expect(find.text('Món gợi ý từ danh mục'), findsOneWidget);
  });

  testWidgets('Dùng bản nháp lấy draft qua API rồi bàn giao bốn trường', (
    tester,
  ) async {
    AssistantPostDraft? draft;
    final client = MockClient((request) async {
      final body = jsonDecode(request.body) as JsonMap;
      final query = body['query'] as String;
      if (query.contains('useAssistantDraft')) {
        expect(body['variables'], {'messageId': '13'});
        return _graphql({
          'useAssistantDraft': {
            'dishName': 'Phở bò',
            'caption': 'Món buổi sáng',
            'restaurantName': 'Quán thử',
            'recipe': {
              'ingredients': ['Bánh phở'],
              'instructions': ['Nấu nước dùng'],
            },
          },
        });
      }
      expect(query, contains('assistantSessions'));
      return _graphql({
        'assistantSessions': {
          'edges': <Object?>[],
          'pageInfo': {'endCursor': null, 'hasNextPage': false},
        },
      });
    });
    addTearDown(client.close);
    final controller = AssistantController(
      AssistantRepository(_transport(client, authenticated: true)),
    );
    addTearDown(controller.dispose);
    controller.sessionId = '7';
    controller.messages = [
      const AssistantMessage(
        '13',
        'assistant',
        'Gợi ý món',
        'OK',
        hasDraft: true,
      ),
    ];
    await tester.pumpWidget(
      MaterialApp(
        home: AssistantScreen(
          controller: controller,
          startCreate: (value) async {
            draft = value;
          },
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Dùng bản nháp'));
    await tester.pumpAndSettle();
    expect(draft?.dishName, 'Phở bò');
    expect(draft?.caption, 'Món buổi sáng');
    expect(draft?.restaurantName, 'Quán thử');
    expect(draft?.ingredients, ['Bánh phở']);
    expect(draft?.instructions, ['Nấu nước dùng']);
  });
}

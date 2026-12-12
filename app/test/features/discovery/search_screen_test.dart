import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/main.dart';

void main() {
  testWidgets(
    'opens search from the app and keeps the indexing notice on empty results',
    (WidgetTester tester) async {
      final transport = GraphQLTransport(
        endpoint: Uri.parse('https://example.test/graphql'),
        client: MockClient((request) async {
          final Map<String, Object?> body =
              jsonDecode(request.body) as Map<String, Object?>;
          expect(body['variables'], {'query': 'phở'});
          return http.Response('{"data":{"search":{"edges":[]}}}', 200);
        }),
        session: MemorySessionStore(),
      );
      await tester.pumpWidget(ToMateToApp(transport: transport));
      await tester.tap(find.byTooltip('Tìm kiếm'));
      await tester.pumpAndSettle();
      const String notice = 'Bài mới có thể mất vài giây để xuất hiện.';
      expect(find.text(notice), findsOneWidget);

      await tester.enterText(find.byType(TextField), ' phở ');
      await tester.testTextInput.receiveAction(TextInputAction.search);
      await tester.pumpAndSettle();

      expect(find.text(notice), findsOneWidget);
      expect(find.text('Chưa có kết quả phù hợp.'), findsOneWidget);

      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('Kiểm tra kết nối S8'), findsOneWidget);
    },
  );
}

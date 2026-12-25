import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:tomateto/features/discovery/explore.dart';

import 'features/social/fake_social_transport.dart';

void main() {
  for (final scenario in [
    ('AI_UNAVAILABLE', 'Trợ lý AI đang tạm gián đoạn'),
    ('REDACTED', 'Chưa nhận được trả lời'),
    ('NETWORK', 'Kết nối bị gián đoạn'),
    ('UNAUTHENTICATED', 'Vui lòng đăng nhập lại'),
    ('INTEGRATION_UNAVAILABLE', 'Chưa nhận được trả lời'),
  ]) {
    testWidgets('Trợ lý hiển thị đúng lỗi ${scenario.$1}', (tester) async {
      final fake = FakeSocialTransport();
      const history = {
        'assistantSessions': {'edges': <Object>[]},
      };
      fake.enqueueData(history);
      await tester.pumpWidget(
        MaterialApp(
          home: Explore(
            transport: fake.transport,
            loggedIn: true,
            login: () {},
          ),
        ),
      );
      await tester.tap(find.text('Trợ lý món ăn'));
      await tester.pumpAndSettle();

      if (scenario.$1 == 'NETWORK') {
        fake.enqueueNetworkError();
      } else if (scenario.$1 == 'REDACTED') {
        fake.enqueueHandler(
          (_) => http.Response(
            '{"data":null,"errors":[{"message":"Subgraph errors redacted"}]}',
            200,
            headers: const {'content-type': 'application/json'},
          ),
        );
      } else if (scenario.$1 == 'AI_UNAVAILABLE') {
        fake.enqueueGraphQLError(
          'INTEGRATION_UNAVAILABLE',
          fieldErrors: [
            {'field': 'message', 'code': 'AI_UNAVAILABLE'},
          ],
        );
      } else {
        fake.enqueueGraphQLError(scenario.$1);
      }
      fake.enqueueData(history);
      await tester.enterText(find.byType(TextField), 'Gợi ý món phở');
      await tester.tap(find.byTooltip('Gửi câu hỏi'));
      await tester.pumpAndSettle();
      expect(find.textContaining(scenario.$2), findsOneWidget);
      expect(
        fake.calls.where((c) => c.query.contains('askAssistant')),
        hasLength(1),
      );
      expect(find.textContaining('Lỗi từ máy chủ'), findsNothing);
      expect(find.textContaining('Subgraph'), findsNothing);
    });
  }
}

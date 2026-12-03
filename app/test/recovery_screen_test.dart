import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/auth/recovery_controller.dart';
import 'package:tomateto/features/auth/recovery_screen.dart';
import 'package:tomateto/main.dart';

GraphQLTransport transport(MockClientHandler handler) => GraphQLTransport(
  endpoint: Uri.http('localhost', '/graphql'),
  client: MockClient(handler),
  session: MemorySessionStore(),
);

http.Response response(Map<String, Object?> body) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), 200);

void main() {
  testWidgets('login opens MH-03 from the app router', (tester) async {
    await tester.pumpWidget(const ToMateToApp());
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(TextButton, 'Đăng nhập'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byType(TextFormField).first,
      'minh@example.test',
    );
    await tester.tap(find.text('Quên mật khẩu?'));
    await tester.pumpAndSettle();
    expect(find.text('Khôi phục mật khẩu'), findsOneWidget);
    expect(find.text('minh@example.test'), findsOneWidget);
    expect(find.text('Đặt mật khẩu mới'), findsNothing);
  }, variant: const TargetPlatformVariant({TargetPlatform.linux}));

  testWidgets('OTP stays on MH-03, MH-05 only opens after verification', (
    tester,
  ) async {
    var verifies = 0;
    final api = transport((request) async {
      final body = jsonDecode(request.body) as Map<String, Object?>;
      final query = body['query'] as String;
      final fields = (body['variables'] as Map)['input'] as Map;
      expect(request.headers['Authorization'], isNull);
      if (query.contains('requestPasswordReset')) {
        expect(fields['email'], 'minh@example.test');
        return response({
          'data': {
            'requestPasswordReset': {'accepted': true},
          },
        });
      }
      if (query.contains('verifyPasswordResetOtp')) {
        verifies++;
        if (verifies == 1) {
          return response({
            'errors': [
              {
                'extensions': {
                  'code': 'VALIDATION_FAILED',
                  'fieldErrors': [
                    {'field': 'otp', 'code': 'OTP_INVALID'},
                  ],
                },
              },
            ],
          });
        }
        expect(fields['otp'], '123456');
        return response({
          'data': {
            'verifyPasswordResetOtp': {
              'resetToken': 'fixture',
              'expiresInSeconds': 900,
            },
          },
        });
      }
      expect(fields['resetToken'], 'fixture');
      expect(fields['newPassword'], fields['confirmPassword']);
      return response({
        'data': {
          'resetPassword': {'success': true},
        },
      });
    });
    await tester.pumpWidget(MaterialApp(home: RecoveryScreen(transport: api)));
    await tester.enterText(find.byType(TextField), 'minh@example.test');
    await tester.tap(find.text('Gửi mã OTP'));
    await tester.pumpAndSettle();
    expect(find.text('Khôi phục mật khẩu'), findsOneWidget);
    expect(find.text('minh@example.test'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '000000');
    await tester.tap(find.text('Xác minh mã'));
    await tester.pumpAndSettle();
    expect(find.text('Mã không hợp lệ hoặc đã hết hạn.'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '123456');
    await tester.tap(find.text('Xác minh mã'));
    await tester.pumpAndSettle();
    expect(find.text('Đặt mật khẩu mới'), findsOneWidget);
    await tester.enterText(find.byType(TextField).at(0), 'new-password');
    await tester.enterText(find.byType(TextField).at(1), 'new-password');
    await tester.tap(find.text('Đặt lại mật khẩu'));
    await tester.pumpAndSettle();
    expect(find.text('Mật khẩu đã được đặt lại.'), findsOneWidget);
  });

  testWidgets('changing email ignores an earlier OTP request response', (
    tester,
  ) async {
    final pending = Completer<http.Response>();
    final controller = RecoveryController(transport((_) => pending.future));
    addTearDown(controller.dispose);
    controller.requestOtp('old@example.test');
    expect(controller.busy, isTrue);
    controller.changeEmail();
    pending.complete(
      response({
        'data': {
          'requestPasswordReset': {'accepted': true},
        },
      }),
    );
    await tester.pump();
    expect(controller.stage, RecoveryStage.email);
    expect(controller.busy, isFalse);
  });

  testWidgets(
    'uses server resend delay and returns to MH-03 for an invalid grant',
    (tester) async {
      var sawReset = false;
      final api = transport((request) async {
        final query = (jsonDecode(request.body) as Map)['query'] as String;
        if (query.contains('requestPasswordReset')) {
          return response({
            'data': {
              'requestPasswordReset': {'accepted': true},
            },
          });
        }
        if (query.contains('resendResetOtp')) {
          return response({
            'errors': [
              {
                'extensions': {'code': 'RATE_LIMITED', 'retryAfterSeconds': 29},
              },
            ],
          });
        }
        if (query.contains('verifyPasswordResetOtp')) {
          return response({
            'data': {
              'verifyPasswordResetOtp': {
                'resetToken': 'fixture',
                'expiresInSeconds': 900,
              },
            },
          });
        }
        sawReset = true;
        return response({
          'errors': [
            {
              'extensions': {'code': 'UNAUTHENTICATED'},
            },
          ],
        });
      });
      final controller = RecoveryController(api);
      addTearDown(controller.dispose);
      controller.requestOtp('minh@example.test');
      await tester.pump();
      expect(controller.stage, RecoveryStage.otp);
      controller.requestOtp('minh@example.test');
      await tester.pump();
      expect(controller.retrySeconds, inInclusiveRange(28, 29));
      expect(controller.stage, RecoveryStage.otp);
      controller.verifyOtp('123456');
      await tester.pump();
      expect(controller.stage, RecoveryStage.newPassword);
      controller.resetPassword('new-password', 'new-password');
      await tester.pump();
      expect(sawReset, isTrue);
      expect(controller.stage, RecoveryStage.email);
      expect(controller.message, 'Quyền đặt lại mật khẩu đã hết hiệu lực.');
      expect(controller.retrySeconds, 0);
    },
  );
}

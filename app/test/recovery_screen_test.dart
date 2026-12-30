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
    expect(find.text(recoveryEmailInstructions), findsOneWidget);
    expect(find.text('minh@example.test'), findsOneWidget);
    expect(find.text('Đặt mật khẩu mới'), findsNothing);
  }, variant: const TargetPlatformVariant({TargetPlatform.linux}));

  testWidgets(
    'MH-05 rejects passwords with missing cases or reuse before accepting a new password',
    (tester) async {
      var verifies = 0;
      var resets = 0;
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
        resets++;
        if (fields['newPassword'] == 'Old-password-long') {
          return response({
            'errors': [
              {
                'extensions': {
                  'code': 'VALIDATION_FAILED',
                  'fieldErrors': [
                    {'field': 'newPassword', 'code': 'PASSWORD_REUSED'},
                  ],
                },
              },
            ],
          });
        }
        return response({
          'data': {
            'resetPassword': {'success': true},
          },
        });
      });
      await tester.pumpWidget(
        MaterialApp(home: RecoveryScreen(transport: api)),
      );
      final emailField = find.byKey(const ValueKey('recovery_email'));
      final otpField = find.byKey(const ValueKey('recovery_otp'));
      expect(find.text(recoveryEmailInstructions), findsOneWidget);
      expect(otpField, findsNothing);
      await tester.enterText(emailField, 'minh@example.test');
      await tester.tap(find.text('Gửi mã OTP'));
      await tester.pumpAndSettle();
      expect(find.text('Khôi phục mật khẩu'), findsOneWidget);
      expect(find.text('minh@example.test'), findsOneWidget);
      expect(tester.widget<TextField>(emailField).readOnly, isTrue);
      expect(find.textContaining('Vui lòng nhập mã bên dưới.'), findsOneWidget);
      expect(find.text('Đặt mật khẩu mới'), findsNothing);
      await tester.enterText(otpField, '000000');
      await tester.tap(find.text('Xác minh mã'));
      await tester.pumpAndSettle();
      expect(find.text('Mã không hợp lệ hoặc đã hết hạn.'), findsOneWidget);
      expect(otpField, findsOneWidget);
      await tester.enterText(otpField, '123456');
      await tester.tap(find.text('Xác minh mã'));
      await tester.pumpAndSettle();
      expect(find.text('Đặt mật khẩu mới'), findsOneWidget);
      expect(find.text('Khôi phục mật khẩu'), findsOneWidget);
      expect(otpField, findsNothing);
      const correctFormat =
          'Đúng định dạng. App sẽ kiểm tra trùng khi bạn lưu.';
      await tester.enterText(find.byType(TextField).at(0), 'Aa123');
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu cần ít nhất 6 ký tự.'), findsOneWidget);
      await tester.enterText(find.byType(TextField).at(0), 'MatKhauMoi012345');
      await tester.enterText(find.byType(TextField).at(1), 'MatKhauKhac012345');
      await tester.pumpAndSettle();
      expect(find.text(correctFormat), findsOneWidget);
      expect(find.text('Mật khẩu xác nhận chưa trùng khớp.'), findsOneWidget);
      await tester.tap(find.text('Đặt lại mật khẩu'));
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu xác nhận chưa trùng khớp.'), findsOneWidget);
      expect(resets, 0);
      for (final incomplete in ['lowercaseonly123', 'UPPERCASEONLY123']) {
        await tester.enterText(find.byType(TextField).at(0), incomplete);
        await tester.enterText(find.byType(TextField).at(1), incomplete);
        await tester.tap(find.text('Đặt lại mật khẩu'));
        await tester.pumpAndSettle();
        expect(find.text(passwordCaseRequired), findsOneWidget);
        expect(resets, 0);
      }
      await tester.enterText(find.byType(TextField).at(0), 'Old-password-long');
      await tester.enterText(find.byType(TextField).at(1), 'Old-password-long');
      await tester.pumpAndSettle();
      expect(find.text('Hai mật khẩu khớp nhau.'), findsOneWidget);
      await tester.tap(find.text('Đặt lại mật khẩu'));
      await tester.pumpAndSettle();
      expect(find.text('Đặt mật khẩu mới'), findsOneWidget);
      expect(
        tester
            .widget<TextField>(find.byType(TextField).first)
            .decoration
            ?.errorText,
        'Mật khẩu mới phải khác mật khẩu gần nhất.',
      );
      expect(find.text(correctFormat), findsNothing);
      await tester.enterText(find.byType(TextField).at(1), 'Other-password');
      await tester.pumpAndSettle();
      expect(
        find.text('Mật khẩu mới phải khác mật khẩu gần nhất.'),
        findsOneWidget,
      );
      await tester.enterText(find.byType(TextField).at(0), 'Đổimật');
      await tester.enterText(find.byType(TextField).at(1), 'Đổimật');
      await tester.tap(find.text('Đặt lại mật khẩu'));
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu đã được đặt lại.'), findsOneWidget);
      expect(resets, 2);
    },
  );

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

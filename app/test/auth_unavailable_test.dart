import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/failure/app_failure.dart';
import 'package:tomateto/core/navigation/navigation_context.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/auth/auth_screen.dart';
import 'package:tomateto/features/auth/recovery_screen.dart';
import 'package:tomateto/features/auth/session_controller.dart';

GraphQLTransport unavailableApi(MemorySessionStore store) => GraphQLTransport(
  endpoint: Uri.http('localhost', '/graphql'),
  session: store,
  client: MockClient((request) async {
    final query = (jsonDecode(request.body) as Map)['query'] as String;
    if (query.contains('registrationUsernameAvailable')) {
      return http.Response(
        '{"data":{"registrationUsernameAvailable":true}}',
        200,
      );
    }
    return http.Response(
      '{"errors":[{"extensions":{"code":"INTEGRATION_UNAVAILABLE"}}]}',
      200,
    );
  }),
);

void main() {
  for (final register in [false, true]) {
    testWidgets(
      'service interruption keeps the ${register ? "registration" : "login"} form',
      (tester) async {
        final store = MemorySessionStore();
        final controller = SessionController(unavailableApi(store), store);
        addTearDown(controller.dispose);
        await tester.pumpWidget(
          MaterialApp(
            home: AuthScreen(
              session: controller,
              navigation: NavigationContext(),
              register: register,
            ),
          ),
        );
        final values = [
          if (register) ...['minh_test', 'Minh'],
          'minh@example.test',
          'MinhExample',
          if (register) 'MinhExample',
        ];
        for (final (index, value) in values.indexed) {
          await tester.enterText(find.byType(TextField).at(index), value);
        }
        await tester.pump(const Duration(milliseconds: 600));
        final button = find.widgetWithText(
          FilledButton,
          register ? 'Gửi mã xác minh' : 'Đăng nhập',
        );
        await tester.ensureVisible(button);
        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(controller.failure?.kind, FailureKind.serviceUnavailable);
        expect(find.text(serviceUnavailableMessage), findsOneWidget);
        expect(find.text('minh@example.test'), findsOneWidget);
        expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
        expect(controller.userId, isNull);
      },
    );
  }

  testWidgets('an unavailable recovery service leaves the address editable', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: RecoveryScreen(transport: unavailableApi(MemorySessionStore())),
      ),
    );
    final email = find.byKey(const ValueKey('recovery_email'));
    await tester.enterText(email, 'minh@example.test');
    await tester.tap(find.text('Gửi mã OTP'));
    await tester.pumpAndSettle();
    expect(find.text(serviceUnavailableMessage), findsOneWidget);
    expect(tester.widget<TextField>(email).readOnly, isFalse);
    expect(find.byKey(const ValueKey('recovery_otp')), findsNothing);
  });
  for (final resetStage in [false, true]) {
    testWidgets(
      'interruption during ${resetStage ? "reset" : "OTP"} allows retry',
      (tester) async {
        final api = GraphQLTransport(
          endpoint: Uri.http('localhost', '/graphql'),
          session: MemorySessionStore(),
          client: MockClient((request) async {
            final operation =
                (jsonDecode(request.body) as Map)['query'] as String;
            if (operation.contains('requestPasswordReset')) {
              return http.Response(
                '{"data":{"requestPasswordReset":{"accepted":true}}}',
                200,
              );
            }
            if (resetStage && operation.contains('verifyPasswordResetOtp')) {
              return http.Response(
                '{"data":{"verifyPasswordResetOtp":{"resetToken":"test","expiresInSeconds":90}}}',
                200,
              );
            }
            return http.Response(
              '{"errors":[{"extensions":{"code":"INTEGRATION_UNAVAILABLE"}}]}',
              200,
            );
          }),
        );
        await tester.pumpWidget(
          MaterialApp(home: RecoveryScreen(transport: api)),
        );
        await tester.enterText(
          find.byKey(const ValueKey('recovery_email')),
          'minh@example.test',
        );
        await tester.tap(find.text('Gửi mã OTP'));
        await tester.pumpAndSettle();
        await tester.enterText(
          find.byKey(const ValueKey('recovery_otp')),
          '123456',
        );
        await tester.tap(find.text('Xác minh mã'));
        await tester.pumpAndSettle();
        if (resetStage) {
          for (final index in [0, 1]) {
            await tester.enterText(
              find.byType(TextField).at(index),
              'NewExample',
            );
          }
          await tester.tap(find.text('Đặt lại mật khẩu'));
          await tester.pumpAndSettle();
        }
        expect(find.text(serviceUnavailableMessage), findsOneWidget);
        final button = find.widgetWithText(
          FilledButton,
          resetStage ? 'Đặt lại mật khẩu' : 'Xác minh mã',
        );
        expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
        expect(find.text('Mật khẩu đã được đặt lại.'), findsNothing);
      },
    );
  }
}

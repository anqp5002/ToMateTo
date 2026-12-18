import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/navigation/navigation_context.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/core/theme/app_tokens.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/auth/auth_screen.dart';
import 'package:tomateto/features/auth/recovery_controller.dart'
    show passwordCaseRequired;
import 'package:tomateto/features/auth/session_controller.dart';

void main() {
  testWidgets(
    'registration input stays readable on the light field background',
    (tester) async {
      final controller = SessionController(null, MemorySessionStore());
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: AuthScreen(
            session: controller,
            navigation: NavigationContext(),
            register: true,
          ),
        ),
      );
      await tester.enterText(find.byType(TextField).first, 'DemoUser');
      await tester.pumpAndSettle();
      expect(find.byType(EditableText), findsNWidgets(5));
      for (final field in tester.widgetList<EditableText>(
        find.byType(EditableText),
      )) {
        expect(field.style.color, AppTokens.ink);
      }
      await tester.enterText(find.byType(TextField).at(1), 'Minh');
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<EditableText>(find.byType(EditableText).first)
            .style
            .color,
        AppTokens.ink,
      );
    },
  );

  testWidgets(
    'registration shows password feedback before submitting and toggles each field',
    (tester) async {
      final controller = SessionController(null, MemorySessionStore());
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        MaterialApp(
          home: AuthScreen(
            session: controller,
            navigation: NavigationContext(),
            register: true,
          ),
        ),
      );

      final password = find.byType(TextField).at(3);
      final confirmation = find.byType(TextField).at(4);
      expect(tester.widget<TextField>(password).obscureText, isTrue);
      expect(tester.widget<TextField>(confirmation).obscureText, isTrue);

      await tester.enterText(password, 'MiNh4');
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu cần ít nhất 6 ký tự.'), findsOneWidget);
      await tester.enterText(password, 'minh42');
      await tester.pumpAndSettle();
      expect(find.text(passwordCaseRequired), findsOneWidget);
      await tester.enterText(password, 'MiNh42');
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu đúng định dạng.'), findsOneWidget);

      await tester.tap(find.byTooltip('Hiện mật khẩu'));
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(password).obscureText, isFalse);
      expect(tester.widget<TextField>(confirmation).obscureText, isTrue);
      await tester.tap(find.byTooltip('Ẩn mật khẩu'));
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(password).obscureText, isTrue);

      await tester.enterText(confirmation, 'MiNh43');
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu nhập lại chưa khớp.'), findsOneWidget);
      await tester.enterText(confirmation, 'MiNh42');
      await tester.pumpAndSettle();
      expect(find.text('Hai mật khẩu khớp nhau.'), findsOneWidget);
      await tester.tap(find.byTooltip('Hiện mật khẩu nhập lại'));
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(confirmation).obscureText, isFalse);
      expect(tester.widget<TextField>(password).obscureText, isTrue);
      await tester.tap(find.byTooltip('Ẩn mật khẩu nhập lại'));
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(confirmation).obscureText, isTrue);

      await tester.enterText(password, 'MiNh44');
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu nhập lại chưa khớp.'), findsOneWidget);
      expect(find.text('Hai mật khẩu khớp nhau.'), findsNothing);
    },
  );

  testWidgets('checks the username while the rest of the form is empty', (
    tester,
  ) async {
    final store = MemorySessionStore();
    final checks = <String, Completer<http.Response>>{};
    final controller = SessionController(
      GraphQLTransport(
        endpoint: Uri.https('example.test', '/graphql'),
        session: store,
        client: MockClient((request) {
          final body = jsonDecode(request.body) as Map;
          expect(body['query'], contains('registrationUsernameAvailable'));
          expect(request.headers['Authorization'], isNull);
          final username = (body['variables'] as Map)['username'] as String;
          return checks
              .putIfAbsent(username, Completer<http.Response>.new)
              .future;
        }),
      ),
      store,
    );
    addTearDown(controller.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: AuthScreen(
          session: controller,
          navigation: NavigationContext(),
          register: true,
        ),
      ),
    );
    final field = find.byKey(const ValueKey('register_username'));
    const duplicate = 'Tên đăng nhập đã được sử dụng. Vui lòng chọn tên khác.';
    await tester.enterText(field, 'hie');
    await tester.pump(const Duration(milliseconds: 200));
    await tester.enterText(field, 'hieu1');
    await tester.pump();
    expect(find.text('Đang kiểm tra tên đăng nhập…'), findsOneWidget);
    expect(checks, isEmpty);
    await tester.pump(const Duration(milliseconds: 450));
    expect(checks.keys, ['hieu1']);
    checks['hieu1']!.complete(
      http.Response('{"data":{"registrationUsernameAvailable":false}}', 200),
    );
    await tester.pumpAndSettle();
    expect(find.text(duplicate), findsOneWidget);
    expect(find.text('Mã xác minh đăng ký'), findsNothing);

    await tester.enterText(field, 'Older_Typing');
    await tester.pump(const Duration(milliseconds: 450));
    await tester.enterText(field, 'Different_Name');
    await tester.pump(const Duration(milliseconds: 450));
    checks['Different_Name']!.complete(
      http.Response('{"data":{"registrationUsernameAvailable":true}}', 200),
    );
    await tester.pumpAndSettle();
    expect(find.text('Tên đăng nhập này có thể sử dụng.'), findsOneWidget);
    checks['Older_Typing']!.complete(
      http.Response('{"data":{"registrationUsernameAvailable":false}}', 200),
    );
    await tester.pumpAndSettle();
    expect(find.text(duplicate), findsNothing);
    expect(find.text('Tên đăng nhập này có thể sử dụng.'), findsOneWidget);
  });

  testWidgets(
    'shows duplicate username under the field before OTP and after a race',
    (tester) async {
      final store = MemorySessionStore();
      var requests = 0;
      const duplicate =
          '{"errors":[{"extensions":{"code":"VALIDATION_FAILED",'
          '"fieldErrors":[{"field":"username","code":"USERNAME_EXISTS"}]}}]}';
      final controller = SessionController(
        GraphQLTransport(
          endpoint: Uri.https('example.test', '/graphql'),
          session: store,
          client: MockClient((request) async {
            final body = jsonDecode(request.body) as Map;
            if ((body['query'] as String).contains(
              'registrationUsernameAvailable',
            )) {
              return http.Response(
                '{"data":{"registrationUsernameAvailable":true}}',
                200,
              );
            }
            requests++;
            return http.Response(
              requests == 2
                  ? '{"data":{"register":{"accepted":true,"registrationToken":"test-ticket"}}}'
                  : duplicate,
              200,
            );
          }),
        ),
        store,
      );
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        MaterialApp(
          home: AuthScreen(
            session: controller,
            navigation: NavigationContext(),
            register: true,
          ),
        ),
      );
      final fields = find.byType(TextFormField);
      final username = find.byKey(const ValueKey('register_username'));
      final otp = find.text('Mã xác minh đăng ký');
      final submit = find.text('Gửi mã xác minh');
      const error = 'Tên đăng nhập đã được sử dụng. Vui lòng chọn tên khác.';
      await tester.enterText(username, 'Taken');
      await tester.enterText(fields.at(1), 'Minh Nguyễn');
      await tester.enterText(fields.at(2), 'minh@example.test');
      await tester.enterText(fields.at(3), 'MiNh42');
      await tester.enterText(fields.at(4), 'MiNh42');
      await tester.ensureVisible(submit);
      await tester.tap(submit);
      await tester.pumpAndSettle();
      final usernameInput = find.descendant(
        of: username,
        matching: find.byType(TextField),
      );
      expect(
        tester.widget<TextField>(usernameInput).decoration?.errorText,
        error,
      );
      expect(otp, findsNothing);
      await tester.enterText(username, 'Another_Name');
      await tester.pumpAndSettle();
      expect(find.text(error), findsNothing);
      await tester.ensureVisible(submit);
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(otp, findsOneWidget);
      await tester.enterText(fields, '123456');
      await tester.tap(find.text('Xác minh đăng ký'));
      await tester.pumpAndSettle();
      expect(otp, findsNothing);
      expect(
        tester.widget<TextField>(usernameInput).decoration?.errorText,
        error,
      );
      expect(requests, 3);
    },
  );

  testWidgets(
    'registration checks confirmation before sending OTP to the entered email',
    (tester) async {
      final store = MemorySessionStore();
      var requests = 0;
      final controller = SessionController(
        GraphQLTransport(
          endpoint: Uri.https('example.test', '/graphql'),
          session: store,
          client: MockClient((request) async {
            final body = jsonDecode(request.body) as Map;
            if ((body['query'] as String).contains(
              'registrationUsernameAvailable',
            )) {
              return http.Response(
                '{"data":{"registrationUsernameAvailable":true}}',
                200,
              );
            }
            requests++;
            expect((body['variables'] as Map)['input'], {
              'email': 'minh@example.test',
              'displayName': 'Minh Nguyễn',
              'username': 'Minh_test',
              'password': 'MiNh42',
              'confirmPassword': 'MiNh42',
            });
            return http.Response(
              '{"data":{"register":{"accepted":true,"registrationToken":"test-ticket"}}}',
              200,
            );
          }),
        ),
        store,
      );
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        MaterialApp(
          home: AuthScreen(
            session: controller,
            navigation: NavigationContext(),
            register: true,
          ),
        ),
      );
      final fields = find.byType(TextFormField);
      expect(fields, findsNWidgets(5));
      await tester.enterText(fields.at(0), 'Minh_test');
      await tester.enterText(fields.at(1), 'Minh Nguyễn');
      await tester.enterText(fields.at(2), 'minh@example.test');
      final submit = find.text('Gửi mã xác minh');
      for (final (value, error) in [
        ('MiNh4', 'Mật khẩu cần ít nhất 6 ký tự.'),
        ('minh42', passwordCaseRequired),
        ('MINH42', passwordCaseRequired),
      ]) {
        await tester.enterText(fields.at(3), value);
        await tester.enterText(fields.at(4), value);
        await tester.ensureVisible(submit);
        await tester.tap(submit);
        await tester.pumpAndSettle();
        expect(find.text(error), findsOneWidget);
        expect(requests, 0);
      }
      await tester.enterText(fields.at(3), 'MiNh42');
      await tester.enterText(fields.at(4), 'MiNh43');
      await tester.ensureVisible(submit);
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(find.text('Mật khẩu nhập lại chưa khớp.'), findsOneWidget);
      expect(requests, 0);
      await tester.enterText(fields.at(4), 'MiNh42');
      await tester.ensureVisible(submit);
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(requests, 1);
      expect(find.text('Mã xác minh đăng ký'), findsOneWidget);
      expect(find.text('minh@example.test'), findsOneWidget);
      expect(await store.readSession(), isNull);
    },
  );
}

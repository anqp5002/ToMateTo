import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/auth/session_controller.dart';

void main() {
  test('configured mobile API requires HTTPS outside local debug', () {
    Uri? endpoint(String value, {bool debug = false}) =>
        configuredGraphQLEndpoint(
          value,
          allowLoopbackHttp: debug,
          allowAndroidEmulatorHttp: debug,
        );
    expect(endpoint('https://api.example.test/graphql'), isNotNull);
    expect(endpoint('http://api.example.test/graphql', debug: true), isNull);
    expect(endpoint('http://10.0.2.2:8000/graphql'), isNull);
    expect(endpoint('http://10.0.2.2:8000/graphql', debug: true), isNotNull);
  });

  test('registration issues no local session until OTP is verified', () async {
    final store = MemorySessionStore();
    final transport = GraphQLTransport(
      endpoint: Uri.https('example.test', '/graphql'),
      session: store,
      client: MockClient((request) async {
        final body = jsonDecode(request.body) as Map;
        final query = body['query'] as String;
        if (query.contains('verifyRegistration')) {
          final input = (body['variables'] as Map)['input'] as Map;
          expect(input['registrationToken'], 'registration-ticket');
          expect(input['otp'], '012345');
          return http.Response(
            '{"data":{"verifyRegistration":{"accessToken":"new-access","expiresInSeconds":900,'
            '"refreshToken":"new-refresh","refreshExpiresInSeconds":1209600,'
            '"user":{"id":"1","displayName":"Minh"}}}}',
            200,
          );
        }
        final input = (body['variables'] as Map)['input'] as Map;
        expect(input['username'], 'minh_test');
        expect(input['confirmPassword'], input['password']);
        return http.Response(
          '{"data":{"register":{"accepted":true,"registrationToken":"registration-ticket"}}}',
          200,
        );
      }),
    );
    final controller = SessionController(transport, store);
    addTearDown(controller.dispose);
    expect(
      await controller.authenticate(
        'minh@example.test',
        'ExamplePasswordLong',
        'Minh',
        username: 'minh_test',
        confirmation: 'ExamplePasswordLong',
      ),
      isTrue,
    );
    expect(await store.readSession(), isNull);
    expect(
      await controller.verifyRegistration('minh@example.test', '012345'),
      isTrue,
    );
    expect(await store.readToken(), 'new-access');
    expect((await store.readSession())?.refreshToken, 'new-refresh');
  });

  test('concurrent requests share one refresh and logout uses the latest refresh token', () async {
    final store = MemorySessionStore();
    final now = DateTime.now();
    await store.setSession(
      SessionSnapshot(
        '1',
        'old-access',
        'Minh',
        now.subtract(const Duration(minutes: 1)),
        refreshToken: 'old-refresh',
        refreshExpiresAt: now.add(const Duration(days: 1)),
      ),
    );
    final entered = Completer<void>();
    final returned = Completer<http.Response>();
    var refreshRequests = 0;
    final transport = GraphQLTransport(
      endpoint: Uri.https('example.test', '/graphql'),
      session: store,
      client: MockClient((request) async {
        final body = jsonDecode(request.body) as Map;
        final query = body['query'] as String;
        final token = (body['variables'] as Map)['token'];
        expect(request.headers['Authorization'], isNull);
        if (query.contains('refreshSession')) {
          expect(token, 'old-refresh');
          refreshRequests++;
          entered.complete();
          return returned.future;
        }
        expect(token, 'new-refresh');
        return http.Response('{"data":{"logout":{"success":true}}}', 200);
      }),
    );
    final controller = SessionController(transport, store);
    addTearDown(controller.dispose);
    await controller.restore();
    final first = controller.readToken();
    await entered.future;
    final second = controller.readToken();
    returned.complete(
      http.Response(
        '{"data":{"refreshSession":{"accessToken":"new-access","expiresInSeconds":900,'
        '"refreshToken":"new-refresh","refreshExpiresInSeconds":1209600,'
        '"user":{"id":"1","displayName":"Minh"}}}}',
        200,
      ),
    );
    expect(await Future.wait([first, second]), ['new-access', 'new-access']);
    expect(refreshRequests, 1);
    expect(await controller.logout(), isTrue);
    expect(await store.readSession(), isNull);
  });

  test('login stores session and confirmed logout clears it', () async {
    final store = MemorySessionStore();
    final client = MockClient((request) async {
      final body = jsonDecode(request.body) as Map;
      final query = body['query'] as String;
      if (query.contains('logout')) {
        expect(request.headers['Authorization'], 'Bearer sample');
        return http.Response('{"data":{"logout":{"success":true}}}', 200);
      }
      expect(request.headers['Authorization'], isNull);
      expect(
        (body['variables'] as Map)['input']['deviceId'],
        'test-installation',
      );
      return http.Response(
        '{"data":{"login":{"accessToken":"sample","expiresInSeconds":604800,'
        '"user":{"id":"1","displayName":"Minh"}}}}',
        200,
      );
    });
    final controller = SessionController(
      GraphQLTransport(
        endpoint: Uri.http('localhost', '/graphql'),
        client: client,
        session: store,
      ),
      store,
      readDeviceId: () async => 'test-installation',
    );
    addTearDown(controller.dispose);
    expect(
      await controller.authenticate('minh@example.test', 'example', null),
      isTrue,
    );
    expect(await store.readToken(), 'sample');
    expect(controller.displayName, 'Minh');
    expect(controller.userId, '1');
    expect(await controller.logout(), isTrue);
    expect(await store.readToken(), isNull);
    expect(controller.userId, isNull);
  });

  test(
    'lost logout response preserves local session until user clears it',
    () async {
      final store = MemorySessionStore();
      await store.setSession(
        SessionSnapshot(
          '1',
          'sample',
          'Minh',
          DateTime.now().add(const Duration(days: 1)),
        ),
      );
      final controller = SessionController(
        GraphQLTransport(
          endpoint: Uri.http('localhost', '/graphql'),
          client: MockClient(
            (_) async => throw http.ClientException('offline'),
          ),
          session: store,
        ),
        store,
      );
      addTearDown(controller.dispose);
      await controller.restore();
      expect(await controller.logout(), isFalse);
      expect(await store.readToken(), 'sample');
      expect(await controller.endLocalSession(), isTrue);
      expect(await store.readToken(), isNull);
      expect(controller.userId, isNull);
    },
  );

  test(
    'server rejection clears only the session used by the request',
    () async {
      final store = MemorySessionStore();
      await store.setSession(
        SessionSnapshot(
          '1',
          'old-token',
          'Minh',
          DateTime.now().add(const Duration(days: 1)),
        ),
      );
      final oldRequestSent = Completer<void>();
      final oldResponse = Completer<http.Response>();
      http.Response rejected() => http.Response(
        '{"data":null,"errors":[{"extensions":{"code":"UNAUTHENTICATED"}}]}',
        200,
      );
      late final SessionController controller;
      final transport = GraphQLTransport(
        endpoint: Uri.http('localhost', '/graphql'),
        session: store,
        onSessionRejected: (token) => controller.handleSessionRejected(token),
        client: MockClient((request) async {
          final query = (jsonDecode(request.body) as Map)['query'] as String;
          if (query.contains('login')) {
            return http.Response(
              '{"data":{"login":{"accessToken":"current-token",'
              '"expiresInSeconds":604800,"user":{"id":"1","displayName":"Minh"}}}}',
              200,
            );
          }
          if (request.headers['Authorization'] == 'Bearer old-token') {
            oldRequestSent.complete();
            return oldResponse.future;
          }
          return rejected();
        }),
      );
      controller = SessionController(transport, store);
      addTearDown(controller.dispose);
      var expiryEvents = 0;
      controller.onExpired = () => expiryEvents++;
      await controller.restore();

      final outstanding = transport.query('query { viewer { id } }');
      await oldRequestSent.future;
      expect(
        await controller.authenticate('minh@example.test', 'example', null),
        isTrue,
      );
      oldResponse.complete(rejected());
      expect((await outstanding).isSuccess, isFalse);
      expect(await store.readToken(), 'current-token');
      expect(expiryEvents, 0);

      final current = await transport.query('query { viewer { id } }');
      expect(current.isSuccess, isFalse);
      expect(await store.readToken(), isNull);
      expect(controller.userId, isNull);
      expect(expiryEvents, 1);
    },
  );
}

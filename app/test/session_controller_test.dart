import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/auth/session_controller.dart';

void main() {
  test('login stores session and confirmed logout clears it', () async {
    final store = MemorySessionStore();
    final client = MockClient((request) async {
      final query = (jsonDecode(request.body) as Map)['query'] as String;
      if (query.contains('logout')) {
        expect(request.headers['Authorization'], 'Bearer sample');
        return http.Response('{"data":{"logout":{"success":true}}}', 200);
      }
      expect(request.headers['Authorization'], isNull);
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

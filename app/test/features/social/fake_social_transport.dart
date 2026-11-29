import 'dart:async';
import 'dart:collection';
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';

/// Một yêu cầu GraphQL đã được ghi nhận bởi [FakeSocialTransport].
final class RecordedGraphQLCall {
  const RecordedGraphQLCall({required this.query, required this.variables});

  final String query;
  final Map<String, Object?> variables;
}

typedef FakeHandler = FutureOr<http.Response> Function(RecordedGraphQLCall);

/// Transport giả cho test FE social, không gọi backend thật.
final class FakeSocialTransport {
  FakeSocialTransport({String? initialToken = 'test-session-token'})
    : session = MemorySessionStore() {
    if (initialToken != null) {
      session.setToken(initialToken);
    }
    transport = GraphQLTransport(
      endpoint: Uri.parse('http://localhost/graphql'),
      client: MockClient(_onHttpPost),
      session: session,
    );
  }

  final MemorySessionStore session;
  late final GraphQLTransport transport;
  final List<RecordedGraphQLCall> calls = <RecordedGraphQLCall>[];
  final Queue<FakeHandler> _queue = Queue<FakeHandler>();

  void enqueueData(Map<String, Object?> data, {int statusCode = 200}) {
    _queue.add(
      (_) => http.Response(
        jsonEncode(<String, Object?>{'data': data}),
        statusCode,
        headers: const <String, String>{
          'content-type': 'application/json; charset=utf-8',
          'x-request-id': 'req-test',
        },
      ),
    );
  }

  void enqueueGraphQLError(
    String code, {
    String message = 'Lỗi từ máy chủ',
    List<Map<String, Object?>>? fieldErrors,
  }) {
    _queue.add(
      (_) => http.Response(
        jsonEncode(<String, Object?>{
          'errors': <Map<String, Object?>>[
            <String, Object?>{
              'message': message,
              'extensions': <String, Object?>{
                'code': code,
                'fieldErrors': ?fieldErrors,
              },
            },
          ],
        }),
        200,
        headers: const <String, String>{
          'content-type': 'application/json; charset=utf-8',
          'x-request-id': 'req-err',
        },
      ),
    );
  }

  void enqueueNetworkError([String message = 'Không có kết nối mạng']) {
    _queue.add((_) => throw http.ClientException(message));
  }

  void enqueueHandler(FakeHandler handler) {
    _queue.add(handler);
  }

  Future<http.Response> _onHttpPost(http.Request request) async {
    final Map<String, Object?> body =
        jsonDecode(request.body) as Map<String, Object?>;
    final RecordedGraphQLCall call = RecordedGraphQLCall(
      query: body['query']! as String,
      variables:
          (body['variables'] as Map<String, Object?>?) ??
          const <String, Object?>{},
    );
    calls.add(call);
    if (_queue.isEmpty) {
      throw StateError('Unexpected GraphQL call: ${call.query}');
    }
    return _queue.removeFirst()(call);
  }
}

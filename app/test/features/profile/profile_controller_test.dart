import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/profile/profile_controller.dart';
import 'package:tomateto/features/profile/profile_repository.dart';

void main() {
  test('tải trang tiếp theo dùng endCursor và giữ các bài trước', () async {
    final pages = <Map<String, dynamic>>[];
    final client = MockClient((request) async {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      final query = body['query'] as String;
      if (!query.contains('profilePosts')) {
        return http.Response(
          jsonEncode({
            'data': {
              'profile': {'id': '1', 'visibleFields': []},
            },
          }),
          200,
        );
      }
      final page =
          (body['variables'] as Map<String, dynamic>)['page']
              as Map<String, dynamic>;
      pages.add(page);
      final second = page['after'] == 'next';
      return http.Response(
        jsonEncode({
          'data': {
            'profilePosts': {
              'edges': [
                {
                  'node': {
                    'postId': second ? '2' : '1',
                    'likeCount': 0,
                    'commentCount': 0,
                  },
                },
              ],
              'pageInfo': {
                'endCursor': second ? null : 'next',
                'hasNextPage': !second,
              },
            },
          },
        }),
        200,
      );
    });
    final transport = GraphQLTransport(
      endpoint: Uri.parse('https://example.test'),
      client: client,
      session: MemorySessionStore(),
    );
    final controller = ProfileController(
      ProfileRepository(transport),
      userId: '1',
    );
    await controller.load();
    await controller.loadMore();
    expect(pages.last['after'], 'next');
    expect(controller.posts.map((post) => post.id), ['1', '2']);
    expect(controller.hasMore, isFalse);
    controller.dispose();
    client.close();
  });
}

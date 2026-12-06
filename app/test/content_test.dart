import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/failure/app_failure.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/core/transport/transport_response.dart';
import 'package:tomateto/features/compose/post_editor_controller.dart';
import 'package:tomateto/features/content_screens.dart';
import 'package:tomateto/features/feed/feed_controller.dart';
import 'package:tomateto/repositories/content_repository.dart';

PostData fixture(String id) => PostData({
  'id': id,
  'dishName': 'Phở bò',
  'caption': '',
  'address': '',
  'priceRange': null,
  'author': <String, Object?>{'id': '1', 'displayName': null},
  'images': <Object?>[],
  'likeCount': 0,
});

final class FakeGateway implements ContentGateway {
  int creates = 0;
  int updates = 0;
  int deletes = 0;
  bool fail = false;
  JsonMap? lastUpdate;
  final List<String> feedModes = [];

  @override
  Future<ContentPage> feed({String? after, String mode = 'LATEST'}) async {
    feedModes.add(mode);
    if (fail) throw const FormatException();
    return ContentPage(
      after == null ? [fixture('1')] : [fixture('1'), fixture('2')],
      after == null ? 'cursor' : null,
      after == null,
    );
  }

  @override
  Future<PostData> post(String id) async => fixture(id);
  @override
  Future<PostData> create(JsonMap input) async {
    creates++;
    throw ContentFailure(AppFailure(FailureKind.outcomeUnknown));
  }

  @override
  Future<PostData> update(String id, JsonMap input) async {
    updates++;
    lastUpdate = input;
    return PostData({...fixture(id).json, ...input});
  }

  @override
  Future<void> delete(String id) async {
    deletes++;
  }

  @override
  Future<ContentPage> myPosts({String? after}) async =>
      ContentPage([fixture('1')], null, false);

  @override
  Future<JsonMap> upload(Uint8List bytes, String name) async => {
    'uploadId': 'ticket',
  };
  @override
  Uri imageUri(String path) => Uri.parse('https://example.invalid$path');
}

void main() {
  test(
    'malformed successful write response becomes unknown and never retries',
    () async {
      var sent = 0;
      final session = MemorySessionStore()..setToken('test-fixture');
      final client = MockClient((request) async {
        sent++;
        return http.Response('{"data":{"createPost":{}}}', 200);
      });
      addTearDown(client.close);
      final url = Uri.parse('http://localhost/graphql');
      final gateway = GraphQLContentRepository(
        transport: GraphQLTransport(
          endpoint: url,
          client: client,
          session: session,
        ),
        client: client,
        session: session,
        baseUri: url,
      );
      final editor = PostEditorController(gateway);
      addTearDown(editor.dispose);
      await editor.submit({'dishName': 'Phở'});
      expect(editor.outcomeUnknown, isTrue);
      await editor.submit({'dishName': 'Phở'});
      expect(sent, 1);
    },
  );

  test('malformed read response preserves existing feed instead of throwing TypeError', () async {
    var sent = 0;
    final session = MemorySessionStore();
    final client = MockClient((request) async {
      sent++;
      return http.Response(
        jsonEncode({
          'data': {
            'feed': {
              'edges': sent == 1
                  ? [
                      {'node': fixture('1').json},
                    ]
                  : null,
              'pageInfo': {'endCursor': 'next', 'hasNextPage': true},
            },
          },
        }),
        200,
        headers: {'content-type': 'application/json; charset=utf-8'},
      );
    });
    addTearDown(client.close);
    final url = Uri.parse('http://localhost/graphql');
    final gateway = GraphQLContentRepository(
      transport: GraphQLTransport(
        endpoint: url,
        client: client,
        session: session,
      ),
      client: client,
      session: session,
      baseUri: url,
    );
    final feed = FeedController(gateway);
    addTearDown(feed.dispose);
    await feed.refresh();
    await feed.loadMore();
    expect(feed.failed, isTrue);
    expect(feed.posts.single.id, '1');
  });

  test('GraphQLContentRepository rejects malformed upload, deletePost, and post responses with FormatException', () async {
    final session = MemorySessionStore()..setToken('tok');
    final endpoint = Uri.parse('http://localhost/graphql');
    var step = 0;
    final client = MockClient((request) async {
      step++;
      return switch (step) {
        1 => http.Response('{"ok":true}', 201),
        2 => http.Response('{"data":{"deletePost":"bad"}}', 200),
        3 => http.Response('{"data":{"post":null}}', 200),
        _ => http.Response('{"data":{"post":{"id":"1"}}}', 200),
      };
    });
    addTearDown(client.close);
    final repo = GraphQLContentRepository(
      transport: GraphQLTransport(
        endpoint: endpoint,
        client: client,
        session: session,
      ),
      client: client,
      session: session,
      baseUri: Uri.parse('http://localhost'),
    );
    await expectLater(
      repo.upload(Uint8List.fromList([1, 2]), 'a.jpg'),
      throwsFormatException,
    );
    await expectLater(repo.delete('1'), throwsFormatException);
    await expectLater(
      repo.post('missing'),
      throwsA(
        isA<ContentFailure>().having(
          (e) => e.failure.kind,
          'kind',
          FailureKind.notFound,
        ),
      ),
    );
    await expectLater(repo.post('malformed'), throwsFormatException);
  });

  test('feed deduplicates pages and retains data on load-more error', () async {
    final gateway = FakeGateway();
    final controller = FeedController(gateway);
    addTearDown(controller.dispose);
    await controller.refresh();
    gateway.fail = true;
    await controller.loadMore();
    expect(controller.posts.length, 1);
    expect(controller.failed, isTrue);
    gateway.fail = false;
    await controller.loadMore();
    expect(controller.posts.map((p) => p.id), ['1', '2']);
  });

  test(
    'unknown write result cannot be submitted again automatically or manually',
    () async {
      final gateway = FakeGateway();
      final controller = PostEditorController(gateway);
      addTearDown(controller.dispose);
      await controller.submit({'dishName': 'Phở'});
      expect(controller.outcomeUnknown, isTrue);
      await controller.submit({'dishName': 'Phở'});
      expect(gateway.creates, 1);
    },
  );

  testWidgets('compose and detail fit 360 by 800', (tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final gateway = FakeGateway();
    await tester.pumpWidget(MaterialApp(home: ComposeScreen(gateway: gateway)));
    await tester.pumpAndSettle();
    expect(find.text('Tên món (bắt buộc)'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(
      MaterialApp(
        home: PostDetailScreen(id: '1', gateway: gateway),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Phở bò'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  test(
    'GraphQLContentRepository.upload handles 413/502 non-JSON and 201 JSON',
    () async {
      final session = MemorySessionStore()..setToken('tok');
      final endpoint = Uri.parse('http://localhost/graphql');
      int step = 0;
      final client = MockClient((_) async {
        step++;
        return switch (step) {
          1 => http.Response('<html>413 Too Large</html>', 413),
          2 => http.Response(
            'Bad Gateway',
            502,
            headers: {'x-request-id': 'r2'},
          ),
          _ => http.Response('{"uploadId":"u-201"}', 201),
        };
      });
      final repo = GraphQLContentRepository(
        transport: GraphQLTransport(
          endpoint: endpoint,
          client: client,
          session: session,
        ),
        client: client,
        session: session,
        baseUri: Uri.parse('http://localhost'),
      );
      final bytes = Uint8List.fromList([1, 2, 3]);
      await expectLater(
        repo.upload(bytes, 'a.jpg'),
        throwsA(
          isA<ContentFailure>().having(
            (e) => e.failure.kind,
            'kind',
            FailureKind.validation,
          ),
        ),
      );
      await expectLater(
        repo.upload(bytes, 'a.jpg'),
        throwsA(
          isA<ContentFailure>()
              .having(
                (e) => e.failure.kind,
                'kind',
                FailureKind.serviceUnavailable,
              )
              .having((e) => e.failure.requestId, 'requestId', 'r2'),
        ),
      );
      final ok = await repo.upload(bytes, 'a.jpg');
      expect(ok['uploadId'], 'u-201');
    },
  );

  test('PostEditorController blocks submit on failed image and retries failed image only', () async {
    final gateway = _MultiImageGateway();
    final controller = PostEditorController(gateway);
    addTearDown(controller.dispose);
    await controller.add(Uint8List.fromList([1]), 'ok.jpg');
    gateway.failUpload = true;
    await controller.add(Uint8List.fromList([2]), 'bad.jpg');

    expect(controller.images.length, 2);
    expect(controller.images[0].uploadId, 'u-1');
    expect(controller.images[1].failed, isTrue);

    final blocked = await controller.submit({'dishName': 'Bún chả'});
    expect(blocked, isNull);
    expect(controller.failure?.kind, FailureKind.validation);
    expect(gateway.creates, 0);

    gateway.failUpload = false;
    await controller.upload(controller.images[1]);
    expect(controller.images[0].uploadId, 'u-1');
    expect(controller.images[1].failed, isFalse);
    expect(controller.images[1].uploadId, 'u-2');

    final created = await controller.submit({'dishName': 'Bún chả'});
    expect(created, isNotNull);
    expect(gateway.creates, 1);
  });

  testWidgets('PostDetailScreen hides empty recipe and shows restaurant', (
    tester,
  ) async {
    final gateway = _DetailGateway();
    await tester.pumpWidget(
      MaterialApp(
        home: PostDetailScreen(id: '1', gateway: gateway),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Công thức'), findsNothing);
    expect(find.text('Quán: Phở Thìn'), findsOneWidget);
    expect(find.text('Địa chỉ quán: 13 Lò Đúc'), findsOneWidget);
  });

  testWidgets(
    'MH-06 ContentHome hides out-of-scope controls and switches LATEST/TRENDING',
    (tester) async {
      final gateway = FakeGateway();
      await tester.pumpWidget(
        MaterialApp(
          home: ContentHome(gateway: gateway, session: MemorySessionStore()),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Bảng tin'), findsOneWidget);
      expect(find.text('Tạo bài'), findsOneWidget);
      expect(find.text('Mới nhất'), findsOneWidget);
      expect(find.text('Đang nổi'), findsOneWidget);
      expect(find.text('Tìm kiếm'), findsNothing);
      expect(find.text('Thích'), findsNothing);
      expect(find.text('Lưu'), findsNothing);

      await tester.tap(find.text('Đang nổi'));
      await tester.pumpAndSettle();
      expect(gateway.feedModes.last, 'TRENDING');

      await tester.tap(find.text('Mới nhất'));
      await tester.pumpAndSettle();
      expect(gateway.feedModes.last, 'LATEST');
    },
  );

  testWidgets(
    'MH-07 PostDetailScreen omits social/owner actions and toggles recipe',
    (tester) async {
      final emptyGateway = _DetailGateway();
      await tester.pumpWidget(
        MaterialApp(
          home: PostDetailScreen(id: '1', gateway: emptyGateway),
        ),
      );
      await tester.pumpAndSettle();
      for (final forbidden in const [
        'Thích',
        'Lưu',
        'Theo dõi',
        'Xóa bài',
        'Sửa bài',
        'Xem hồ sơ',
      ]) {
        expect(find.text(forbidden), findsNothing);
      }
      expect(find.text('Công thức'), findsNothing);

      final recipeGateway = _RecipeDetailGateway();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: PostDetailScreen(
            key: const ValueKey('recipe-detail'),
            id: '2',
            gateway: recipeGateway,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Công thức'), findsOneWidget);
      expect(find.text('• Bánh phở'), findsNothing);
      await tester.ensureVisible(find.text('Công thức'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Công thức'));
      await tester.pumpAndSettle();
      expect(find.text('• Bánh phở'), findsOneWidget);
      expect(find.text('Ninh xương 6 tiếng'), findsOneWidget);
    },
  );

  testWidgets('MH-09 EditPostScreen prefills PostData and saves via update', (
    tester,
  ) async {
    final gateway = FakeGateway();
    const post = PostData({
      'id': 'p1',
      'dishName': 'Bún bò Huế',
      'caption': 'Đậm đà',
      'address': '10 Lê Lợi',
      'priceRange': 'FROM_50K_TO_100K',
      'author': <String, Object?>{'id': '1', 'displayName': 'Bình'},
      'images': <Object?>[],
      'likeCount': 0,
      'restaurant': <String, Object?>{'id': 'r1', 'name': 'Quán O Xuân'},
      'recipe': <String, Object?>{
        'ingredients': <Object?>['Bún', 'Giò heo'],
        'instructions': <Object?>['Nấu nước dùng'],
      },
    });
    await tester.pumpWidget(
      MaterialApp(
        home: EditPostScreen(post: post, gateway: gateway),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Chỉnh sửa bài'), findsOneWidget);
    expect(find.text('Bún bò Huế'), findsOneWidget);
    expect(find.text('Quán O Xuân'), findsOneWidget);
    expect(find.text('10 Lê Lợi'), findsOneWidget);
    expect(find.text('Đậm đà'), findsOneWidget);
    expect(find.text('Bún\nGiò heo'), findsOneWidget);
    expect(find.text('Nấu nước dùng'), findsOneWidget);

    await tester.ensureVisible(find.text('Lưu thay đổi'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Lưu thay đổi'));
    await tester.pumpAndSettle();

    expect(gateway.updates, 1);
    expect(gateway.lastUpdate?['dishName'], 'Bún bò Huế');
    expect(gateway.lastUpdate?['restaurantId'], 'r1');
  });

  testWidgets(
    'MH-07 PostDetailScreen shows owner actions and confirms delete',
    (tester) async {
      final gateway = _DetailGateway();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: PostDetailScreen(id: '1', gateway: gateway, viewerId: '1'),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Sửa bài'), findsOneWidget);
      expect(find.text('Xóa bài'), findsOneWidget);

      await tester.ensureVisible(find.text('Xóa bài'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Xóa bài'));
      await tester.pumpAndSettle();

      expect(find.text('Xác nhận xóa'), findsOneWidget);
      await tester.tap(find.text('Xóa'));
      await tester.pumpAndSettle();

      expect(gateway.deletes, 1);
    },
  );

  testWidgets(
    'ImageCarousel shows gradient fallback and emoji when urls is empty',
    (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: ImageCarousel(urls: <String>[])),
        ),
      );
      expect(find.text('🍜'), findsOneWidget);
      final decorated = tester.widget<DecoratedBox>(find.byType(DecoratedBox));
      expect(
        (decorated.decoration as BoxDecoration).gradient,
        isA<LinearGradient>(),
      );
    },
  );

  testWidgets(
    'PostCard renders fallback image, dish, author/place, and open button without like/save',
    (tester) async {
      var opened = false;
      const post = PostData({
        'id': 'p2',
        'dishName': 'Cơm tấm',
        'caption': '',
        'address': '12 Nguyễn Huệ',
        'priceRange': null,
        'author': <String, Object?>{'id': '1', 'displayName': 'Chi'},
        'images': <Object?>[],
        'likeCount': 0,
        'restaurant': <String, Object?>{'id': 'r2', 'name': 'Cơm Tấm Ba Ghiền'},
      });
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 580),
                  child: PostCard(post: post, onOpen: () => opened = true),
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.text('🍜'), findsOneWidget);
      expect(find.text('Cơm tấm'), findsOneWidget);
      expect(find.text('Chi'), findsOneWidget);
      expect(find.text('Cơm Tấm Ba Ghiền'), findsWidgets);
      expect(find.text('Xem bài'), findsNothing);
      expect(find.text('Thích'), findsNothing);
      expect(find.text('Lưu'), findsNothing);
      await tester.tap(find.text('Cơm tấm'));
      await tester.pumpAndSettle();
      expect(opened, isTrue);
    },
  );

  testWidgets(
    'MH-06 ContentHome uses single-column Facebook feed on wide desktop',
    (tester) async {
      tester.view.physicalSize = const Size(1200, 800);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final gateway = _MultiPostGateway();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: ContentHome(gateway: gateway, session: MemorySessionStore()),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byType(SliverGrid), findsNothing);
      expect(find.byType(SliverList), findsOneWidget);

      await tester.drag(find.byType(CustomScrollView), const Offset(0, -350));
      await tester.pumpAndSettle();

      final cards = find.byType(PostCard);
      expect(cards, findsAtLeastNWidgets(2));

      final firstRect = tester.getRect(cards.at(0));
      final secondRect = tester.getRect(cards.at(1));
      expect(firstRect.width, lessThanOrEqualTo(600));
      expect(secondRect.width, lessThanOrEqualTo(600));
      expect(secondRect.left, equals(firstRect.left));
      expect(secondRect.top, greaterThan(firstRect.top));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'PostCard renders 4 Facebook-style tiers, PhotoCollage, and omits out-of-scope buttons',
    (tester) async {
      var opened = false;
      const post = PostData({
        'id': 'p3',
        'dishName': 'Bánh mì chảo',
        'caption': 'Nóng giòn, pate béo ngậy',
        'address': '25 Hàng Bài',
        'priceRange': 'FROM_50K_TO_100K',
        'author': <String, Object?>{'id': '1', 'displayName': 'minh Anh'},
        'images': <Object?>[
          <String, Object?>{'url': '/img/1.jpg'},
          <String, Object?>{'url': '/img/2.jpg'},
          <String, Object?>{'url': '/img/3.jpg'},
        ],
        'likeCount': 0,
      });
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 580),
                  child: PostCard(post: post, onOpen: () => opened = true),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('M'), findsOneWidget);
      expect(find.text('minh Anh'), findsOneWidget);
      expect(find.text('Bánh mì chảo'), findsOneWidget);
      expect(find.text('Nóng giòn, pate béo ngậy'), findsOneWidget);
      expect(find.text('50.000–100.000đ'), findsOneWidget);
      expect(find.byType(PhotoCollage), findsOneWidget);
      expect(find.text('3 ảnh'), findsOneWidget);
      expect(find.text('Xem bài'), findsNothing);

      for (final forbidden in const [
        'Thích',
        'Lưu',
        'Bình luận',
        'Chia sẻ',
        'Theo dõi',
      ]) {
        expect(find.text(forbidden), findsNothing);
      }

      await tester.tap(find.text('Bánh mì chảo'));
      await tester.pumpAndSettle();
      expect(opened, isTrue);
    },
  );

  testWidgets(
    'PostCard without images, caption, or priceRange renders fallback cleanly on 360x800',
    (tester) async {
      tester.view.physicalSize = const Size(360, 800);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      const post = PostData({
        'id': 'p4',
        'dishName': 'Hủ tiếu Nam Vang',
        'caption': '',
        'address': '',
        'priceRange': null,
        'author': <String, Object?>{'id': '2', 'displayName': 'Lan'},
        'images': <Object?>[],
        'likeCount': 0,
      });
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: PostCard(post: post, onOpen: () {}),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('L'), findsOneWidget);
      expect(find.text('Lan'), findsOneWidget);
      expect(find.text('Hủ tiếu Nam Vang'), findsOneWidget);
      expect(find.text('🍜'), findsOneWidget);
      expect(find.text('Xem bài'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('PhotoCollage renders 1, 2, and 3 images without +N overlay', (
    tester,
  ) async {
    for (final count in const [1, 2, 3]) {
      final urls = List<String>.generate(
        count,
        (i) => 'https://example.invalid/img/$i.jpg',
      );
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(body: PhotoCollage(urls: urls)),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byType(Image), findsNWidgets(count));
      expect(find.textContaining('+'), findsNothing);
    }
  });

  testWidgets('PhotoCollage renders 4 images in 2x2 grid without +N overlay', (
    tester,
  ) async {
    const urls = <String>[
      'https://example.invalid/img/0.jpg',
      'https://example.invalid/img/1.jpg',
      'https://example.invalid/img/2.jpg',
      'https://example.invalid/img/3.jpg',
    ];
    await tester.pumpWidget(
      MaterialApp(
        theme: buildAppTheme(),
        home: const Scaffold(body: PhotoCollage(urls: urls)),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byType(Image), findsNWidgets(4));
    expect(find.textContaining('+'), findsNothing);
  });

  testWidgets(
    'PhotoCollage renders 5 images with +1 overlay and triggers onTap',
    (tester) async {
      var tapped = false;
      const urls = <String>[
        'https://example.invalid/img/0.jpg',
        'https://example.invalid/img/1.jpg',
        'https://example.invalid/img/2.jpg',
        'https://example.invalid/img/3.jpg',
        'https://example.invalid/img/4.jpg',
      ];
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: PhotoCollage(urls: urls, onTap: () => tapped = true),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byType(Image), findsNWidgets(4));
      expect(find.text('+1'), findsOneWidget);

      await tester.tap(find.byType(PhotoCollage));
      expect(tapped, isTrue);
    },
  );

  testWidgets(
    'PostCard renders homemade post with recipe chip, preview, and no stray dot',
    (tester) async {
      const post = PostData({
        'id': 'p-homemade',
        'dishName': 'Thịt kho tàu',
        'caption': 'Mềm thơm đưa cơm',
        'address': '',
        'priceRange': 'FROM_50K_TO_100K',
        'createdAt': '2026-01-01T00:00:00Z',
        'author': <String, Object?>{'id': '1', 'displayName': 'Hà'},
        'images': <Object?>[],
        'likeCount': 0,
        'recipe': <String, Object?>{
          'ingredients': <Object?>['Thịt ba chỉ', 'Trứng cút', 'Nước dừa'],
          'instructions': <Object?>['Kho lửa nhỏ 30 phút'],
        },
      });
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Scaffold(
            body: SingleChildScrollView(
              child: PostCard(post: post, onOpen: () {}),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Hà'), findsOneWidget);
      expect(find.text('1/1/2026'), findsOneWidget);
      expect(find.text('1/1/2026 · '), findsNothing);
      expect(find.text('Tự nấu · Có công thức'), findsOneWidget);
      expect(find.text('50.000–100.000đ'), findsOneWidget);
      expect(find.text('3 nguyên liệu · 1 bước'), findsOneWidget);
      expect(find.text('Thịt ba chỉ, Trứng cút, Nước dừa'), findsOneWidget);
      expect(find.text('Có công thức'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'PostDetailScreen homemade post hides restaurant, shows chip, and expands recipe by default',
    (tester) async {
      final gateway = _HomemadeRecipeDetailGateway();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: PostDetailScreen(id: '3', gateway: gateway),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Tự nấu tại nhà'), findsOneWidget);
      expect(find.textContaining('Quán:'), findsNothing);
      expect(find.text('Công thức'), findsOneWidget);
      expect(find.text('• Thịt ba chỉ'), findsOneWidget);
      expect(find.text('• Trứng cút'), findsOneWidget);
      expect(find.text('Kho lửa nhỏ'), findsOneWidget);

      await tester.tap(find.text('Công thức'));
      await tester.pumpAndSettle();
      expect(find.text('• Thịt ba chỉ'), findsNothing);
      expect(find.text('Kho lửa nhỏ'), findsNothing);
    },
  );

  testWidgets(
    'ImageCarousel switches between all 4 images via arrows and thumbnails',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: const Scaffold(
            body: SingleChildScrollView(
              child: ImageCarousel(
                urls: <String>[
                  'http://example.com/1.jpg',
                  'http://example.com/2.jpg',
                  'http://example.com/3.jpg',
                  'http://example.com/4.jpg',
                ],
                height: 220,
              ),
            ),
          ),
        ),
      );
      await tester.pump();

      expect(find.text('1/4'), findsOneWidget);
      expect(find.byIcon(Icons.chevron_left), findsNothing);
      expect(find.byIcon(Icons.chevron_right), findsOneWidget);

      await tester.tap(find.byIcon(Icons.chevron_right));
      await tester.pumpAndSettle();
      expect(find.text('2/4'), findsOneWidget);
      expect(find.byIcon(Icons.chevron_left), findsOneWidget);

      await tester.tap(find.byIcon(Icons.chevron_left));
      await tester.pumpAndSettle();
      expect(find.text('1/4'), findsOneWidget);
    },
  );
}

final class _MultiPostGateway extends FakeGateway {
  @override
  Future<ContentPage> feed({String? after, String mode = 'LATEST'}) async =>
      ContentPage([fixture('1'), fixture('2'), fixture('3')], null, false);
}

final class _MultiImageGateway extends FakeGateway {
  bool failUpload = false;
  int _uploads = 0;

  @override
  Future<JsonMap> upload(Uint8List bytes, String name) async {
    if (failUpload) {
      throw ContentFailure(
        AppFailure(FailureKind.validation, apiCode: 'PAYLOAD_TOO_LARGE'),
      );
    }
    _uploads++;
    return {'uploadId': 'u-$_uploads'};
  }

  @override
  Future<PostData> create(JsonMap input) async {
    creates++;
    return fixture('created');
  }
}

final class _DetailGateway extends FakeGateway {
  @override
  Future<PostData> post(String id) async => PostData({
    'id': id,
    'dishName': 'Phở bò',
    'caption': 'Ngon',
    'address': '13 Lò Đúc',
    'priceRange': null,
    'author': <String, Object?>{'id': '1', 'displayName': 'An'},
    'images': <Object?>[],
    'likeCount': 3,
    'recipe': <String, Object?>{
      'ingredients': <Object?>[],
      'instructions': <Object?>[],
    },
    'restaurant': <String, Object?>{
      'id': 'r1',
      'name': 'Phở Thìn',
      'address': '13 Lò Đúc',
    },
  });
}

final class _RecipeDetailGateway extends FakeGateway {
  @override
  Future<PostData> post(String id) async => PostData({
    'id': id,
    'dishName': 'Phở bò',
    'caption': 'Ngon',
    'address': '',
    'priceRange': null,
    'author': <String, Object?>{'id': '1', 'displayName': 'An'},
    'images': <Object?>[],
    'likeCount': 0,
    'restaurant': <String, Object?>{
      'id': 'r1',
      'name': 'Phở Thìn',
      'address': '13 Lò Đúc',
    },
    'recipe': <String, Object?>{
      'ingredients': <Object?>['Bánh phở'],
      'instructions': <Object?>['Ninh xương 6 tiếng'],
    },
  });
}

final class _HomemadeRecipeDetailGateway extends FakeGateway {
  @override
  Future<PostData> post(String id) async => PostData({
    'id': id,
    'dishName': 'Thịt kho tàu',
    'caption': 'Nấu tại nhà',
    'address': '',
    'priceRange': null,
    'author': <String, Object?>{'id': '1', 'displayName': 'Hà'},
    'images': <Object?>[],
    'likeCount': 0,
    'recipe': <String, Object?>{
      'ingredients': <Object?>['Thịt ba chỉ', 'Trứng cút'],
      'instructions': <Object?>['Kho lửa nhỏ'],
    },
  });
}

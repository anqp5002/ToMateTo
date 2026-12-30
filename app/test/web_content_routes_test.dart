import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/navigation/app_router.dart';
import 'package:tomateto/core/navigation/navigation_context.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/auth/session_controller.dart';
import 'package:tomateto/features/web/web_content.dart';
import 'package:tomateto/repositories/content_repository.dart';

void main() {
  Future<GoRouter> start(
    WidgetTester tester,
    String initial, {
    String? viewer,
    bool profileUnavailable = false,
    VoidCallback? onFeedRead,
  }) async {
    final client = MockClient((request) async {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      final query = body['query'] as String;
      if (query.contains('feed(')) onFeedRead?.call();
      if (profileUnavailable && query.contains('query Profile(')) {
        return http.Response(
          '{"errors":[{"extensions":{"code":"INTEGRATION_UNAVAILABLE"}}]}',
          200,
        );
      }
      final data = query.contains('post(id:')
          ? {
              'post': {
                'id': '42',
                'dishName': 'Bún bò Huế',
                'author': {'id': '12'},
                'images': <Object>[],
                'likeCount': 0,
              },
            }
          : query.contains('query DiscoverySearch')
          ? {
              'search': {
                'edges': [
                  {
                    'node': {
                      'post': {
                        'id': '42',
                        'dishName': 'Bún bò Huế',
                        'caption': 'Mô tả món trong kết quả',
                        'author': {'displayName': 'Minh'},
                      },
                    },
                  },
                ],
              },
            }
          : query.contains('query Profile(')
          ? {
              'profile': {
                'id': '12',
                'displayName': 'Minh công khai',
                'visibleFields': ['displayName'],
                'bio': 'Giới thiệu riêng',
                'email': 'private@example.test',
              },
            }
          : query.contains('myPosts(')
          ? {
              'myPosts': {
                'edges': [
                  {
                    'node': {
                      'id': '42',
                      'dishName': 'Bài của mình',
                      'author': {'id': '12'},
                      'images': <Object>[],
                      'likeCount': 0,
                    },
                  },
                ],
                'pageInfo': {'hasNextPage': false, 'endCursor': null},
              },
            }
          : query.contains('profilePosts(')
          ? {
              'profilePosts': {
                'edges': <Object>[],
                'pageInfo': {'hasNextPage': false, 'endCursor': null},
              },
            }
          : {
              'feed': {
                'edges': <Object>[],
                'pageInfo': {'hasNextPage': false, 'endCursor': null},
              },
            };
      return http.Response.bytes(utf8.encode(jsonEncode({'data': data})), 200);
    });
    final store = MemorySessionStore();
    final endpoint = Uri.parse('https://example.test/graphql');
    final transport = GraphQLTransport(
      endpoint: endpoint,
      client: client,
      session: store,
    );
    final session = SessionController(transport, store);
    if (viewer != null) {
      await tester.runAsync(() async {
        await store.setSession(
          SessionSnapshot(
            viewer,
            'test-session',
            'Minh từ phiên',
            DateTime.now().add(const Duration(minutes: 10)),
          ),
        );
        await session.restore();
      });
    }
    final router = buildAppRouter(
      home: (_) => const SizedBox.shrink(),
      navigation: NavigationContext(),
      authPage: (_, state) =>
          Scaffold(body: Text(state.uri.queryParameters['returnTo'] ?? '')),
      webContent: WebContent(
        gateway: GraphQLContentRepository(
          transport: transport,
          client: client,
          session: store,
          baseUri: endpoint,
        ),
        transport: transport,
        session: session,
        logout: (_) async {},
      ).routes,
    );
    addTearDown(() {
      router.dispose();
      session.dispose();
      client.close();
    });
    router.go(initial);
    await tester.pumpWidget(MaterialApp.router(routerConfig: router));
    await tester.pumpAndSettle();
    return router;
  }

  testWidgets('direct post URL loads a post on a narrow layout', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(390, 820);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    final router = await start(tester, '/posts/42');
    expect(find.text('Bún bò Huế'), findsOneWidget);
    expect(tester.takeException(), isNull);
    router.pop();
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/');
  });

  testWidgets('brand opens the feed and reloads it on repeated presses', (
    tester,
  ) async {
    var feedReads = 0;
    final router = await start(
      tester,
      '/posts/42',
      viewer: '12',
      onFeedRead: () => feedReads++,
    );
    await tester.tap(find.byTooltip('Tải lại bảng tin'));
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/');
    expect(find.byTooltip('Tài khoản'), findsOneWidget);
    final previous = feedReads;
    await tester.tap(find.byTooltip('Tải lại bảng tin'));
    await tester.pumpAndSettle();
    expect(feedReads, previous + 1);
    expect(router.routeInformationProvider.value.uri.path, '/');
    expect(find.byTooltip('Tài khoản'), findsOneWidget);
  });

  testWidgets('guest opening a private URL retains its return destination', (
    tester,
  ) async {
    final router = await start(tester, '/collections/42');
    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, '/login');
    expect(uri.queryParameters['returnTo'], '/collections/42');
  });

  testWidgets(
    'leaving the Web composer through navigation protects its draft',
    (tester) async {
      final router = await start(tester, '/posts/new', viewer: '12');
      await tester.enterText(find.byType(TextField).first, 'Bún riêu');
      router.go('/search');
      await tester.pumpAndSettle();
      expect(find.text('Bỏ bản nháp?'), findsOneWidget);
      await tester.tap(find.text('Tiếp tục soạn'));
      await tester.pumpAndSettle();
      expect(find.text('Bún riêu'), findsOneWidget);
      expect(router.routeInformationProvider.value.uri.path, '/posts/new');
      router.go('/search');
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bỏ bản nháp'));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/search');
    },
  );

  testWidgets('desktop navigation reaches search and collapses on resize', (
    tester,
  ) async {
    final initialOption = GoRouter.optionURLReflectsImperativeAPIs;
    GoRouter.optionURLReflectsImperativeAPIs = true;
    addTearDown(() => GoRouter.optionURLReflectsImperativeAPIs = initialOption);
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1280, 900);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    final router = await start(tester, '/');
    expect(find.byTooltip('Tìm kiếm'), findsOneWidget);
    expect(find.byTooltip('Khám phá'), findsOneWidget);
    expect(find.widgetWithText(ListTile, 'Tìm món'), findsNothing);
    expect(find.widgetWithText(ListTile, 'Khám phá'), findsNothing);
    await tester.tap(find.byTooltip('Tìm kiếm'));
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/search');
    expect(find.byType(TextField), findsOneWidget);
    expect(
      tester.widget<EditableText>(find.byType(EditableText)).focusNode.hasFocus,
      isTrue,
    );
    await tester.enterText(find.byType(TextField), 'Bún');
    final detail = router.push<bool>('/posts/42');
    await tester.pumpAndSettle();
    expect(find.text('Bún bò Huế'), findsOneWidget);
    router.pop();
    await detail;
    await tester.pumpAndSettle();
    expect(find.text('Bún'), findsOneWidget);
    await tester.binding.setSurfaceSize(const Size(390, 820));
    await tester.pumpAndSettle();
    expect(find.text('Bún'), findsOneWidget);
    expect(tester.takeException(), isNull);
    router.go('/');
    await tester.pumpAndSettle();
    expect(find.text('Tìm món'), findsNothing);
    expect(find.byTooltip('Tìm kiếm'), findsOneWidget);
    expect(find.byType(NavigationBar), findsOneWidget);
    final explore = find.byWidgetPredicate(
      (widget) => widget is NavigationDestination && widget.label == 'Khám phá',
    );
    await tester.tap(explore);
    await tester.pumpAndSettle();
    expect(find.text('Quán gần đây'), findsOneWidget);
  });

  testWidgets('guest Like asks for sign in with the post as return target', (
    tester,
  ) async {
    final router = await start(tester, '/posts/42');
    final like = find.byKey(const Key('like_button'));
    await tester.ensureVisible(like);
    await tester.tap(like);
    await tester.pumpAndSettle();
    final location = router.routeInformationProvider.value.uri;
    expect(location.path, '/login');
    expect(location.queryParameters['reason'], 'post');
    expect(location.queryParameters['returnTo'], '/posts/42');
    expect(location.queryParameters['expired'], isNull);
  });

  testWidgets('search submit updates URL, result opens Duy search target', (
    tester,
  ) async {
    final initialOption = GoRouter.optionURLReflectsImperativeAPIs;
    GoRouter.optionURLReflectsImperativeAPIs = true;
    addTearDown(() => GoRouter.optionURLReflectsImperativeAPIs = initialOption);
    final router = await start(tester, '/search');
    await tester.enterText(find.byType(TextField), 'Bún');
    await tester.tap(find.byTooltip('Tìm ngay'));
    await tester.pumpAndSettle();
    expect(
      router.routeInformationProvider.value.uri.queryParameters['q'],
      'Bún',
    );
    expect(
      find.text('Bài viết · Minh · Mô tả món trong kết quả'),
      findsOneWidget,
    );
    await tester.tap(find.text('Bún bò Huế'));
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/posts/42');
    router.pop();
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/search');
    expect(find.text('Bún bò Huế'), findsOneWidget);
  });

  testWidgets('explore asks guest to log in for the selected assistant route', (
    tester,
  ) async {
    final initialOption = GoRouter.optionURLReflectsImperativeAPIs;
    GoRouter.optionURLReflectsImperativeAPIs = true;
    addTearDown(() => GoRouter.optionURLReflectsImperativeAPIs = initialOption);
    final router = await start(tester, '/explore');
    await tester.tap(find.text('Trợ lý món ăn'));
    await tester.pumpAndSettle();
    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, '/login');
    expect(uri.queryParameters['returnTo'], '/assistant');
  });

  testWidgets('public profile hides private data and owner actions', (
    tester,
  ) async {
    await start(tester, '/profiles/12');
    expect(find.text('Minh công khai'), findsOneWidget);
    expect(find.text('Giới thiệu riêng'), findsNothing);
    expect(find.text('private@example.test'), findsNothing);
    expect(find.text('Sửa hồ sơ'), findsNothing);
    expect(find.text('Chưa có bài viết'), findsOneWidget);
  });

  testWidgets('guest opening the editor returns to the editor after login', (
    tester,
  ) async {
    final router = await start(tester, '/me/edit');
    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, '/login');
    expect(uri.queryParameters['returnTo'], '/me/edit');
  });

  testWidgets('leaving a directly opened profile editor goes to own profile', (
    tester,
  ) async {
    final router = await start(tester, '/me/edit', viewer: '12');
    await tester.tap(find.byTooltip('Quay lại'));
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/profiles/12');
  });

  testWidgets(
    'owner can read own posts and edit a local draft when Social is down',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(390, 900));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final initialOption = GoRouter.optionURLReflectsImperativeAPIs;
      GoRouter.optionURLReflectsImperativeAPIs = true;
      addTearDown(
        () => GoRouter.optionURLReflectsImperativeAPIs = initialOption,
      );
      final router = await start(
        tester,
        '/profiles/12',
        viewer: '12',
        profileUnavailable: true,
      );
      expect(find.text('Minh từ phiên'), findsOneWidget);
      expect(find.text('Bài của mình'), findsOneWidget);
      expect(find.text('Theo dõi'), findsNothing);
      await tester.tap(find.text('Sửa hồ sơ'));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/me/edit');
      final save = find.widgetWithText(FilledButton, 'Lưu thông tin');
      expect(tester.widget<FilledButton>(save).onPressed, isNull);
      expect(find.text('Chưa tải được thiết lập hiện tại'), findsWidgets);
      await tester.enterText(find.byType(TextField).last, 'Món Việt');
      await tester.tap(find.byTooltip('Quay lại'));
      await tester.pumpAndSettle();
      expect(find.text('Bỏ thay đổi?'), findsOneWidget);
      await tester.tap(find.text('Tiếp tục chỉnh'));
      await tester.pumpAndSettle();
      expect(find.text('Món Việt'), findsOneWidget);
      await tester.tap(find.byTooltip('Quay lại'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bỏ thay đổi'));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/profiles/12');
    },
  );
}

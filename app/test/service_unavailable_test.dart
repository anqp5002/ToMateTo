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
import 'package:tomateto/features/content/compose_screen.dart';
import 'package:tomateto/features/content/edit_post_screen.dart';
import 'package:tomateto/features/content/feed_screen.dart';
import 'package:tomateto/features/content/post_detail_screen.dart';
import 'package:tomateto/features/profile/profile_controller.dart';
import 'package:tomateto/features/profile/profile_repository.dart';
import 'package:tomateto/features/profile/profile_screen.dart';
import 'package:tomateto/features/social/collection_detail_screen.dart';
import 'package:tomateto/features/social/collection_list_screen.dart';
import 'package:tomateto/features/social/social_models.dart';
import 'package:tomateto/features/social/social_repository.dart';
import 'package:tomateto/repositories/content_repository.dart';
import 'package:tomateto/shared/widgets/service_unavailable_banner.dart';

import 'features/social/fake_social_transport.dart';

PostData _postFixture(String id) => PostData(<String, Object?>{
  'id': id,
  'dishName': 'Phở bò',
  'caption': 'Nước dùng thanh',
  'address': '13 Lý Quốc Sư',
  'priceRange': null,
  'author': <String, Object?>{'id': '1', 'displayName': 'Minh'},
  'images': <Object?>[],
  'likeCount': 3,
});

final class _UnavailableContentGateway implements ContentGateway {
  int feedCalls = 0;
  int postCalls = 0;
  int createCalls = 0;
  int updateCalls = 0;

  bool failFeed = true;
  bool failPost = true;
  bool failCreate = true;
  bool failUpdate = true;

  AppFailure _unavailable() => AppFailure(
    FailureKind.serviceUnavailable,
    apiCode: 'INTEGRATION_UNAVAILABLE',
  );

  @override
  Future<ContentPage> feed({String? after, String mode = 'LATEST'}) async {
    feedCalls++;
    if (failFeed) throw ContentFailure(_unavailable());
    return ContentPage(<PostData>[_postFixture('1')], null, false);
  }

  @override
  Future<PostData> post(String id) async {
    postCalls++;
    if (failPost) throw ContentFailure(_unavailable());
    return _postFixture(id);
  }

  @override
  Future<PostData> create(JsonMap input) async {
    createCalls++;
    if (failCreate) throw ContentFailure(_unavailable());
    return _postFixture('99');
  }

  @override
  Future<PostData> update(String id, JsonMap input) async {
    updateCalls++;
    if (failUpdate) throw ContentFailure(_unavailable());
    return PostData(<String, Object?>{..._postFixture(id).json, ...input});
  }

  @override
  Future<void> delete(String id) async {}

  @override
  Future<ContentPage> myPosts({String? after}) async =>
      ContentPage(<PostData>[_postFixture('1')], null, false);

  @override
  Future<JsonMap> upload(Uint8List bytes, String name) async =>
      <String, Object?>{'uploadId': 'u1'};

  @override
  Uri imageUri(String path) => Uri.parse('https://example.invalid$path');
}

void main() {
  group('INTEGRATION_UNAVAILABLE trên các màn hình FE', () {
    testWidgets('ContentHome hiện banner chung và thử lại thành công', (
      WidgetTester tester,
    ) async {
      final _UnavailableContentGateway gateway = _UnavailableContentGateway();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: ContentHome(gateway: gateway),
        ),
      );
      await tester.pumpAndSettle();

      expect(gateway.feedCalls, 1);
      expect(find.byType(ServiceUnavailableBanner), findsOneWidget);
      expect(
        find.text(ServiceUnavailableBanner.defaultMessage),
        findsOneWidget,
      );
      expect(find.text('Mới nhất'), findsOneWidget);
      expect(find.text('Đang nổi'), findsOneWidget);
      expect(find.text('Tạo bài'), findsOneWidget);

      gateway.failFeed = false;
      await tester.tap(find.text('Thử lại'));
      await tester.pumpAndSettle();

      expect(gateway.feedCalls, 2);
      expect(find.byType(ServiceUnavailableBanner), findsNothing);
      expect(find.text('Phở bò'), findsOneWidget);
    });

    testWidgets('PostDetailScreen hiện banner chung và thử lại thành công', (
      WidgetTester tester,
    ) async {
      final _UnavailableContentGateway gateway = _UnavailableContentGateway();
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: PostDetailScreen(id: '1', gateway: gateway),
        ),
      );
      await tester.pumpAndSettle();

      expect(gateway.postCalls, 1);
      expect(find.byType(ServiceUnavailableBanner), findsOneWidget);
      expect(
        find.text(ServiceUnavailableBanner.defaultMessage),
        findsOneWidget,
      );

      gateway.failPost = false;
      await tester.tap(find.text('Thử lại'));
      await tester.pumpAndSettle();

      expect(gateway.postCalls, 2);
      expect(find.byType(ServiceUnavailableBanner), findsNothing);
      expect(find.text('Phở bò'), findsOneWidget);
    });

    testWidgets('ComposeScreen chỉ đăng lại sau khi kiểm tra và xác nhận', (
      WidgetTester tester,
    ) async {
      final _UnavailableContentGateway gateway = _UnavailableContentGateway();
      bool popped = false;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Builder(
            builder: (BuildContext context) => Scaffold(
              body: ElevatedButton(
                onPressed: () async {
                  final Object? res = await Navigator.of(context).push<Object?>(
                    MaterialPageRoute<Object?>(
                      builder: (_) => ComposeScreen(gateway: gateway),
                    ),
                  );
                  popped = res != null;
                },
                child: const Text('Open'),
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Open'));
      await tester.pumpAndSettle();

      await tester.enterText(find.byType(TextField).first, 'Bún chả');
      await tester.ensureVisible(find.text('Đăng bài'));
      await tester.tap(find.text('Đăng bài'));
      await tester.pumpAndSettle();

      expect(gateway.createCalls, 1);
      expect(find.text('Thử lại'), findsNothing);
      expect(find.textContaining('Chưa thấy bài tương tự'), findsOneWidget);
      gateway.failCreate = false;
      await tester.ensureVisible(find.text('Đăng lại…'));
      await tester.tap(find.text('Đăng lại…'));
      await tester.pumpAndSettle();
      expect(gateway.createCalls, 1);
      await tester.tap(find.text('Vẫn đăng lại'));
      await tester.pumpAndSettle();

      expect(gateway.createCalls, 2);
      expect(popped, isTrue);
    });

    testWidgets('EditPostScreen hiện banner chung và thử lại thành công', (
      WidgetTester tester,
    ) async {
      final _UnavailableContentGateway gateway = _UnavailableContentGateway();
      bool popped = false;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildAppTheme(),
          home: Builder(
            builder: (BuildContext context) => Scaffold(
              body: ElevatedButton(
                onPressed: () async {
                  final PostData? res = await Navigator.of(context)
                      .push<PostData>(
                        MaterialPageRoute<PostData>(
                          builder: (_) => EditPostScreen(
                            post: _postFixture('1'),
                            gateway: gateway,
                          ),
                        ),
                      );
                  popped = res != null;
                },
                child: const Text('Open'),
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Open'));
      await tester.pumpAndSettle();

      await tester.ensureVisible(find.text('Lưu thay đổi'));
      await tester.tap(find.text('Lưu thay đổi'));
      await tester.pumpAndSettle();

      expect(gateway.updateCalls, 1);
      expect(find.byType(ServiceUnavailableBanner), findsOneWidget);
      expect(
        find.text(ServiceUnavailableBanner.defaultMessage),
        findsOneWidget,
      );

      gateway.failUpdate = false;
      await tester.ensureVisible(find.text('Thử lại'));
      await tester.tap(find.text('Thử lại'));
      await tester.pumpAndSettle();

      expect(gateway.updateCalls, 2);
      expect(popped, isTrue);
    });

    testWidgets(
      'ProfileScreen hiện banner chung khi tải hồ sơ hoặc tải bài viết gặp INTEGRATION_UNAVAILABLE',
      (WidgetTester tester) async {
        int profileCalls = 0;
        int postsCalls = 0;
        final MockClient client = MockClient((http.Request request) async {
          final Map<String, dynamic> body =
              jsonDecode(request.body) as Map<String, dynamic>;
          final String query = body['query'] as String;
          if (query.contains('profilePosts')) {
            postsCalls++;
            if (postsCalls == 1) {
              return http.Response(
                jsonEncode(<String, Object?>{
                  'errors': <Map<String, Object?>>[
                    <String, Object?>{
                      'message': 'unavailable',
                      'extensions': <String, Object?>{
                        'code': 'INTEGRATION_UNAVAILABLE',
                      },
                    },
                  ],
                }),
                200,
              );
            }
            return http.Response(
              jsonEncode(<String, Object?>{
                'data': <String, Object?>{
                  'profilePosts': <String, Object?>{
                    'edges': <Object?>[],
                    'pageInfo': <String, Object?>{
                      'endCursor': null,
                      'hasNextPage': false,
                    },
                  },
                },
              }),
              200,
            );
          }

          profileCalls++;
          if (profileCalls == 1) {
            return http.Response(
              jsonEncode(<String, Object?>{
                'errors': <Map<String, Object?>>[
                  <String, Object?>{
                    'message': 'unavailable',
                    'extensions': <String, Object?>{
                      'code': 'INTEGRATION_UNAVAILABLE',
                    },
                  },
                ],
              }),
              200,
            );
          }
          return http.Response(
            jsonEncode(<String, Object?>{
              'data': <String, Object?>{
                'profile': <String, Object?>{
                  'id': '1',
                  'username': 'minh',
                  'displayName': 'Minh',
                  'bio': 'Thích ăn ngon',
                  'avatarUrl': null,
                  'visibleFields': <String>['bio'],
                  'postCount': 0,
                  'followerCount': 5,
                  'followingCount': 2,
                  'isFollowing': false,
                },
              },
            }),
            200,
            headers: const <String, String>{
              'content-type': 'application/json; charset=utf-8',
            },
          );
        });

        final GraphQLTransport transport = GraphQLTransport(
          endpoint: Uri.parse('https://example.test/graphql'),
          client: client,
          session: MemorySessionStore(),
        );
        final ProfileController controller = ProfileController(
          ProfileRepository(transport),
          userId: '1',
        );
        addTearDown(() {
          controller.dispose();
          client.close();
        });

        await tester.pumpWidget(
          MaterialApp(
            theme: buildAppTheme(),
            home: ProfileScreen(controller: controller, isOwner: false),
          ),
        );
        await tester.pumpAndSettle();

        expect(profileCalls, 1);
        expect(find.byType(ServiceUnavailableBanner), findsOneWidget);
        expect(
          find.text(ServiceUnavailableBanner.defaultMessage),
          findsOneWidget,
        );

        // Thử lại tải hồ sơ -> hồ sơ lên, nhưng profilePosts trả INTEGRATION_UNAVAILABLE.
        await tester.tap(find.text('Thử lại'));
        await tester.pumpAndSettle();

        expect(profileCalls, 2);
        expect(postsCalls, 1);
        expect(find.text('Minh'), findsOneWidget);
        expect(find.text('Theo dõi'), findsOneWidget);
        expect(find.byType(ServiceUnavailableBanner), findsOneWidget);

        // Thử lại tải bài viết -> thành công.
        await tester.tap(find.text('Thử lại'));
        await tester.pumpAndSettle();

        expect(postsCalls, 2);
        expect(find.byType(ServiceUnavailableBanner), findsNothing);
        expect(find.text('Chưa có bài viết'), findsOneWidget);
      },
    );

    testWidgets(
      'CollectionListScreen hiện banner chung và thử lại thành công',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport();
        fake.enqueueGraphQLError('INTEGRATION_UNAVAILABLE');
        fake.enqueueData(<String, Object?>{
          'myCollections': <String, Object?>{
            'edges': <Map<String, Object?>>[
              <String, Object?>{
                'cursor': 'c1',
                'node': <String, Object?>{
                  'id': '1',
                  'name': 'Đã lưu',
                  'isDefault': true,
                  'itemCount': 1,
                },
              },
            ],
            'pageInfo': <String, Object?>{
              'endCursor': null,
              'hasNextPage': false,
            },
          },
        });

        final CollectionListController controller = CollectionListController(
          SocialRepository(fake.transport),
        );
        addTearDown(controller.dispose);

        await tester.pumpWidget(
          MaterialApp(
            theme: buildAppTheme(),
            home: CollectionListScreen(controller: controller),
          ),
        );
        await tester.pumpAndSettle();

        expect(fake.calls.length, 1);
        expect(find.byType(ServiceUnavailableBanner), findsOneWidget);
        expect(
          find.text(ServiceUnavailableBanner.defaultMessage),
          findsOneWidget,
        );
        expect(
          find.byKey(const Key('create_collection_button')),
          findsOneWidget,
        );

        await tester.tap(find.text('Thử lại'));
        await tester.pumpAndSettle();

        expect(fake.calls.length, 2);
        expect(find.byType(ServiceUnavailableBanner), findsNothing);
        expect(find.text('Đã lưu'), findsOneWidget);
      },
    );

    testWidgets(
      'CollectionDetailScreen hiện banner chung và thử lại thành công',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport();
        fake.enqueueGraphQLError('INTEGRATION_UNAVAILABLE');
        fake.enqueueData(<String, Object?>{
          'collectionItems': <String, Object?>{
            'edges': <Map<String, Object?>>[
              <String, Object?>{
                'cursor': 'c1',
                'node': <String, Object?>{
                  'postId': '10',
                  'authorId': '2',
                  'authorDisplayName': 'An',
                  'captionExcerpt': 'Bún bò Huế',
                  'firstImageUrl': null,
                  'likeCount': 4,
                  'commentCount': 1,
                  'likedByMe': false,
                  'savedByMe': true,
                  'createdAt': '2026-01-01T00:00:00Z',
                },
              },
            ],
            'pageInfo': <String, Object?>{
              'endCursor': null,
              'hasNextPage': false,
            },
          },
        });

        final CollectionDetailController controller =
            CollectionDetailController(
              repository: SocialRepository(fake.transport),
              collection: const CollectionSummary(
                id: '2',
                name: 'Quán quen',
                isDefault: false,
                itemCount: 1,
              ),
            );
        addTearDown(controller.dispose);

        await tester.pumpWidget(
          MaterialApp(
            theme: buildAppTheme(),
            home: CollectionDetailScreen(controller: controller),
          ),
        );
        await tester.pumpAndSettle();

        expect(fake.calls.length, 1);
        expect(find.byType(ServiceUnavailableBanner), findsOneWidget);
        expect(
          find.text(ServiceUnavailableBanner.defaultMessage),
          findsOneWidget,
        );
        expect(find.text('Quán quen'), findsOneWidget);
        expect(
          find.byKey(const Key('rename_collection_button')),
          findsOneWidget,
        );

        await tester.tap(find.text('Thử lại'));
        await tester.pumpAndSettle();

        expect(fake.calls.length, 2);
        expect(find.byType(ServiceUnavailableBanner), findsNothing);
        expect(find.text('Bún bò Huế'), findsOneWidget);
      },
    );
  });
}

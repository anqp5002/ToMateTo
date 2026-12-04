import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/features/social/collection_detail_screen.dart';
import 'package:tomateto/features/social/collection_list_screen.dart';
import 'package:tomateto/features/social/save_button.dart';
import 'package:tomateto/features/social/social_models.dart';
import 'package:tomateto/features/social/social_repository.dart';

import 'fake_social_transport.dart';

void main() {
  group('TC-FE-1302 MH-12 CollectionListScreen', () {
    testWidgets(
      'TC-FE-1302: khi chưa có bộ riêng chỉ hiện "Đã lưu"; tạo bộ mới cập nhật ngay không cần tải lại',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport();
        fake.enqueueData(<String, Object?>{
          'myCollections': <String, Object?>{
            'edges': <Map<String, Object?>>[
              <String, Object?>{
                'cursor': 'c1',
                'node': <String, Object?>{
                  'id': '1',
                  'name': 'Đã lưu',
                  'isDefault': true,
                  'itemCount': 2,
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
          MaterialApp(home: CollectionListScreen(controller: controller)),
        );
        await tester.pumpAndSettle();

        // Chỉ hiện duy nhất bộ mặc định "Đã lưu".
        expect(find.text('Đã lưu'), findsOneWidget);
        expect(find.text('Mặc định · 2 bài viết'), findsOneWidget);
        expect(controller.state.items.length, 1);

        // Bấm Tạo bộ -> điền tên -> gửi mutation -> danh sách cập nhật ngay.
        fake.enqueueData(<String, Object?>{
          'createCollection': <String, Object?>{
            'id': '2',
            'name': 'Quán ăn đêm',
            'isDefault': false,
            'itemCount': 0,
          },
        });
        await tester.tap(find.byKey(const Key('create_collection_button')));
        await tester.pumpAndSettle();

        await tester.enterText(
          find.byKey(const Key('create_collection_name_field')),
          'Quán ăn đêm',
        );
        await tester.tap(
          find.byKey(const Key('confirm_create_collection_button')),
        );
        await tester.pumpAndSettle();

        expect(find.text('Đã lưu'), findsOneWidget);
        expect(find.text('Quán ăn đêm'), findsOneWidget);
        expect(controller.state.items.length, 2);
        // Chỉ 2 lượt gọi (myCollections + createCollection), không cần tải lại app.
        expect(fake.calls.length, 2);
      },
    );

    testWidgets(
      'trùng tên bộ hiện lỗi VALIDATION_FAILED · DUPLICATE trong dialog',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport();
        fake.enqueueData(<String, Object?>{
          'myCollections': <String, Object?>{
            'edges': <Map<String, Object?>>[
              <String, Object?>{
                'cursor': 'c1',
                'node': <String, Object?>{
                  'id': '1',
                  'name': 'Đã lưu',
                  'isDefault': true,
                  'itemCount': 0,
                },
              },
            ],
            'pageInfo': <String, Object?>{
              'endCursor': null,
              'hasNextPage': false,
            },
          },
        });
        fake.enqueueGraphQLError(
          'VALIDATION_FAILED',
          fieldErrors: <Map<String, Object?>>[
            <String, Object?>{'field': 'name', 'code': 'DUPLICATE'},
          ],
        );

        final CollectionListController controller = CollectionListController(
          SocialRepository(fake.transport),
        );
        addTearDown(controller.dispose);

        await tester.pumpWidget(
          MaterialApp(home: CollectionListScreen(controller: controller)),
        );
        await tester.pumpAndSettle();

        await tester.tap(find.byKey(const Key('create_collection_button')));
        await tester.pumpAndSettle();
        await tester.enterText(
          find.byKey(const Key('create_collection_name_field')),
          'Đã lưu',
        );
        await tester.tap(
          find.byKey(const Key('confirm_create_collection_button')),
        );
        await tester.pumpAndSettle();

        expect(find.text('Tên bộ sưu tập đã tồn tại.'), findsOneWidget);
      },
    );

    testWidgets('lỗi mạng hiện nút Thử lại và tải lại thành công', (
      WidgetTester tester,
    ) async {
      final FakeSocialTransport fake = FakeSocialTransport();
      fake.enqueueNetworkError();

      final CollectionListController controller = CollectionListController(
        SocialRepository(fake.transport),
      );
      addTearDown(controller.dispose);

      await tester.pumpWidget(
        MaterialApp(home: CollectionListScreen(controller: controller)),
      );
      await tester.pumpAndSettle();

      expect(find.text('Chưa tải được dữ liệu.'), findsOneWidget);
      expect(find.text('Thử lại'), findsOneWidget);

      fake.enqueueData(<String, Object?>{
        'myCollections': <String, Object?>{
          'edges': <Map<String, Object?>>[
            <String, Object?>{
              'cursor': 'c1',
              'node': <String, Object?>{
                'id': '1',
                'name': 'Đã lưu',
                'isDefault': true,
                'itemCount': 0,
              },
            },
          ],
          'pageInfo': <String, Object?>{
            'endCursor': null,
            'hasNextPage': false,
          },
        },
      });
      await tester.tap(find.text('Thử lại'));
      await tester.pumpAndSettle();

      expect(find.text('Đã lưu'), findsOneWidget);
    });

    testWidgets('khách chưa đăng nhập hiện nút Đăng nhập', (
      WidgetTester tester,
    ) async {
      final FakeSocialTransport fake = FakeSocialTransport(initialToken: null);
      bool loginTapped = false;
      final CollectionListController controller = CollectionListController(
        SocialRepository(fake.transport),
      );
      addTearDown(controller.dispose);

      await tester.pumpWidget(
        MaterialApp(
          home: CollectionListScreen(
            controller: controller,
            onAuthRequired: () => loginTapped = true,
          ),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('collections_login_button')));
      expect(loginTapped, isTrue);
    });
  });

  group('MH-13 CollectionDetailScreen & SaveButton', () {
    testWidgets(
      'bộ mặc định không có nút đổi tên/xoá; bộ riêng có đủ nút và bỏ lưu được',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport();
        fake.enqueueData(<String, Object?>{
          'collectionItems': <String, Object?>{
            'edges': <Map<String, Object?>>[],
            'pageInfo': <String, Object?>{
              'endCursor': null,
              'hasNextPage': false,
            },
          },
        });

        final CollectionDetailController defaultController =
            CollectionDetailController(
              repository: SocialRepository(fake.transport),
              collection: const CollectionSummary(
                id: '1',
                name: 'Đã lưu',
                isDefault: true,
                itemCount: 0,
              ),
            );
        addTearDown(defaultController.dispose);

        await tester.pumpWidget(
          MaterialApp(
            home: CollectionDetailScreen(controller: defaultController),
          ),
        );
        await tester.pumpAndSettle();

        expect(find.byKey(const Key('rename_collection_button')), findsNothing);
        expect(find.byKey(const Key('delete_collection_button')), findsNothing);
        expect(
          find.text('Chưa có bài viết nào trong bộ sưu tập này.'),
          findsOneWidget,
        );

        // Bộ riêng có đủ nút đổi tên/xoá và bỏ lưu bài trong bộ.
        fake.enqueueData(<String, Object?>{
          'collectionItems': <String, Object?>{
            'edges': <Map<String, Object?>>[
              <String, Object?>{
                'cursor': 'item1',
                'node': <String, Object?>{
                  'postId': '55',
                  'authorId': '9',
                  'authorDisplayName': 'Bếp nhà',
                  'captionExcerpt': 'Bún bò Huế',
                  'firstImageUrl': null,
                  'likeCount': 4,
                  'commentCount': 0,
                  'likedByMe': true,
                  'savedByMe': true,
                  'createdAt': '2026-11-29T10:00:00Z',
                },
              },
            ],
            'pageInfo': <String, Object?>{
              'endCursor': null,
              'hasNextPage': false,
            },
          },
        });
        fake.enqueueData(<String, Object?>{
          'removeSavedPost': <String, Object?>{
            'saved': false,
            'collectionId': '2',
          },
        });

        final CollectionDetailController customController =
            CollectionDetailController(
              repository: SocialRepository(fake.transport),
              collection: const CollectionSummary(
                id: '2',
                name: 'Quán bún',
                isDefault: false,
                itemCount: 1,
              ),
            );
        addTearDown(customController.dispose);

        await tester.pumpWidget(
          MaterialApp(
            home: CollectionDetailScreen(controller: customController),
          ),
        );
        await tester.pumpAndSettle();

        expect(
          find.byKey(const Key('rename_collection_button')),
          findsOneWidget,
        );
        expect(
          find.byKey(const Key('delete_collection_button')),
          findsOneWidget,
        );
        expect(find.text('Bún bò Huế'), findsOneWidget);

        await tester.tap(find.byKey(const Key('remove_saved_post_55')));
        await tester.pumpAndSettle();
        expect(find.text('Bún bò Huế'), findsNothing);
      },
    );

    testWidgets(
      'SaveButton mở sheet chọn bộ và gọi savePost cập nhật lạc quan',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport();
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
        fake.enqueueData(<String, Object?>{
          'savePost': <String, Object?>{'saved': true, 'collectionId': '1'},
        });

        final SaveController controller = SaveController(
          repository: SocialRepository(fake.transport),
          postId: '77',
          initialSaved: false,
        );
        addTearDown(controller.dispose);

        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: Center(child: SaveButton(controller: controller)),
            ),
          ),
        );
        await tester.tap(find.byKey(const Key('save_button')));
        await tester.pumpAndSettle();

        await tester.tap(find.text('Đã lưu'));
        await tester.pumpAndSettle();

        expect(controller.saved, isTrue);
        expect(controller.collectionId, '1');
        expect(find.byIcon(Icons.bookmark), findsOneWidget);
      },
    );
  });
}

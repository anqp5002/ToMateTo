import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:tomateto/features/social/like_button.dart';
import 'package:tomateto/features/social/social_repository.dart';

import 'fake_social_transport.dart';

Widget _wrap(Widget child) => MaterialApp(
  home: Scaffold(body: Center(child: child)),
);

void main() {
  group('TC-FE-1301 LikeButton', () {
    testWidgets(
      'TC-FE-1301: mất mạng -> rollback trạng thái cũ, hiện snackbar lỗi, không kẹt đang gửi',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport();
        final Completer<http.Response> pending = Completer<http.Response>();
        fake.enqueueHandler((_) => pending.future);

        final LikeController controller = LikeController(
          repository: SocialRepository(fake.transport),
          postId: '101',
          initialLiked: false,
          initialLikeCount: 5,
        );
        addTearDown(controller.dispose);

        await tester.pumpWidget(_wrap(LikeButton(controller: controller)));
        expect(find.text('5'), findsOneWidget);
        expect(find.byIcon(Icons.favorite_border), findsOneWidget);

        // Bấm thích -> cập nhật lạc quan ngay trước khi mạng trả lời.
        await tester.tap(find.byKey(const Key('like_button')));
        await tester.pump();
        expect(controller.liked, isTrue);
        expect(controller.likeCount, 6);
        expect(controller.isSubmitting, isTrue);
        expect(find.text('6'), findsOneWidget);
        expect(find.byIcon(Icons.favorite), findsOneWidget);

        // Kiểm tra payload gửi trạng thái mong muốn `liked: true` (không toggle).
        expect(fake.calls.length, 1);
        expect(fake.calls.single.variables, <String, Object?>{
          'postId': '101',
          'liked': true,
        });

        // Mạng gặp lỗi -> rollback về (false, 5), hiện snackbar, mở khoá submitting.
        fake.enqueueNetworkError();
        pending.completeError(http.ClientException('Mất kết nối'));
        await tester.pumpAndSettle();

        expect(controller.liked, isFalse);
        expect(controller.likeCount, 5);
        expect(controller.isSubmitting, isFalse);
        expect(find.text('5'), findsOneWidget);
        expect(controller.stale, isTrue);
        expect(find.byIcon(Icons.refresh), findsOneWidget);
        expect(
          find.text('Chưa xác nhận lượt thích. Bấm để kiểm tra lại.'),
          findsOneWidget,
        );

        // First click after a lost response only reads the confirmed state.
        fake.enqueueData({
          'post': {'id': '101', 'isLikedByViewer': false, 'likeCount': 5},
        });
        await tester.tap(find.byKey(const Key('like_button')));
        await tester.pumpAndSettle();
        expect(controller.stale, isFalse);
        expect(fake.calls, hasLength(3));
        expect(fake.calls.last.query, contains('ReadPostLike'));
        expect(
          fake.calls.where((call) => call.query.contains('setLike')),
          hasLength(1),
        );
        expect(find.byIcon(Icons.favorite_border), findsOneWidget);
        // A new explicit tap can now perform a mutation.
        fake.enqueueData(<String, Object?>{
          'setLike': <String, Object?>{
            'postId': '101',
            'liked': true,
            'likeCount': 6,
          },
        });
        await tester.tap(find.byKey(const Key('like_button')));
        await tester.pumpAndSettle();

        expect(controller.liked, isTrue);
        expect(controller.likeCount, 6);
        expect(controller.isSubmitting, isFalse);
        expect(find.text('6'), findsOneWidget);
      },
    );

    testWidgets(
      'khách chưa đăng nhập bấm thích -> gọi onAuthRequired, rollback và không kẹt',
      (WidgetTester tester) async {
        final FakeSocialTransport fake = FakeSocialTransport(
          initialToken: null,
        );
        bool authRequested = false;
        final LikeController controller = LikeController(
          repository: SocialRepository(fake.transport),
          postId: '202',
          initialLiked: false,
          initialLikeCount: 0,
        );
        addTearDown(controller.dispose);

        await tester.pumpWidget(
          _wrap(
            LikeButton(
              controller: controller,
              onAuthRequired: () => authRequested = true,
            ),
          ),
        );

        await tester.tap(find.byKey(const Key('like_button')));
        await tester.pumpAndSettle();

        expect(authRequested, isTrue);
        expect(controller.liked, isFalse);
        expect(controller.likeCount, 0);
        expect(controller.isSubmitting, isFalse);
        expect(fake.calls, isEmpty);
        expect(
          find.text('Phiên đã hết. Vui lòng đăng nhập lại.'),
          findsOneWidget,
        );
      },
    );

    testWidgets('bỏ thích gửi đúng trạng thái mong muốn liked=false', (
      WidgetTester tester,
    ) async {
      final FakeSocialTransport fake = FakeSocialTransport();
      fake.enqueueHandler(
        (RecordedGraphQLCall call) => http.Response(
          jsonEncode(<String, Object?>{
            'data': <String, Object?>{
              'setLike': <String, Object?>{
                'postId': call.variables['postId'],
                'liked': false,
                'likeCount': 2,
              },
            },
          }),
          200,
        ),
      );

      final LikeController controller = LikeController(
        repository: SocialRepository(fake.transport),
        postId: '303',
        initialLiked: true,
        initialLikeCount: 3,
      );
      addTearDown(controller.dispose);

      await tester.pumpWidget(_wrap(LikeButton(controller: controller)));
      await tester.tap(find.byKey(const Key('like_button')));
      await tester.pumpAndSettle();

      expect(fake.calls.single.variables, <String, Object?>{
        'postId': '303',
        'liked': false,
      });
      expect(controller.liked, isFalse);
      expect(controller.likeCount, 2);
    });
  });
}

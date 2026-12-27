import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/core/result/result.dart';
import 'package:tomateto/features/profile/profile_repository.dart';
import 'package:tomateto/features/profile/web_profile_screen.dart';

void main() {
  testWidgets(
    'saves profile and visibility without discarding the other draft',
    (tester) async {
      List<String>? savedFields;
      String? savedBio;
      await tester.pumpWidget(
        MaterialApp(
          home: WebProfileEditor(
            load: () async => const Profile(
              id: '1',
              displayName: 'Minh',
              visibleFields: ['displayName', 'city'],
            ),
            saveProfile:
                ({required displayName, required bio, avatarUploadId}) async {
                  savedBio = bio;
                  return Result.success(
                    Profile(
                      id: '1',
                      displayName: displayName,
                      bio: bio,
                      visibleFields: const ['displayName', 'city'],
                    ),
                  );
                },
            saveVisibility: (fields) async {
              savedFields = fields;
              return Result.success(fields);
            },
            sessionName: null,
            uploadAvatar: null,
            loadAvatar: null,
            imageUri: Uri.parse,
            onSaved: () {},
            onBack: () {},
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).last, 'Món Việt');
      await tester.tap(find.widgetWithText(FilledButton, 'Lưu thông tin'));
      await tester.pumpAndSettle();
      expect(savedBio, 'Món Việt');
      expect(find.text('Đã lưu thông tin hồ sơ.'), findsOneWidget);
      final privacy = find.widgetWithText(CheckboxListTile, 'Giới thiệu');
      await tester.ensureVisible(privacy);
      await tester.tap(privacy);
      await tester.pumpAndSettle();
      final save = find.widgetWithText(FilledButton, 'Lưu công khai');
      await tester.ensureVisible(save);
      expect(tester.widget<FilledButton>(save).onPressed, isNotNull);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(savedFields, unorderedEquals(['displayName', 'city', 'bio']));
      expect(find.text('Món Việt'), findsOneWidget);
    },
  );
}

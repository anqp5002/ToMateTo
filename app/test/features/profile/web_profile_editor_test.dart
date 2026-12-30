import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/core/result/result.dart';
import 'package:tomateto/features/profile/profile_repository.dart';
import 'package:tomateto/features/profile/web_profile_screen.dart';

void main() {
  testWidgets(
    'saves profile and visibility without discarding the other draft',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(390, 850));
      addTearDown(() => tester.binding.setSurfaceSize(null));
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
      final infoSave = find.widgetWithText(FilledButton, 'Lưu thông tin');
      expect(tester.widget<FilledButton>(infoSave).onPressed, isNull);
      final bio = find.byType(TextField).last;
      await tester.enterText(bio, 'Bản nháp');
      await tester.pumpAndSettle();
      final undoInfo = find.widgetWithText(TextButton, 'Hoàn tác thông tin');
      await tester.ensureVisible(undoInfo);
      await tester.tap(undoInfo);
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(bio).controller!.text, isEmpty);
      expect(tester.widget<FilledButton>(infoSave).onPressed, isNull);
      await tester.enterText(bio, 'Món Việt');
      await tester.pumpAndSettle();
      await tester.ensureVisible(infoSave);
      await tester.tap(infoSave);
      await tester.pumpAndSettle();
      expect(savedBio, 'Món Việt');
      expect(find.text('Đã lưu thông tin hồ sơ.'), findsOneWidget);
      final privacy = find.byKey(const ValueKey('profile-visibility-bio'));
      await tester.ensureVisible(privacy);
      expect(tester.widget<DropdownButton<bool>>(privacy).value, isFalse);
      await tester.tap(privacy);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Công khai').hitTestable().last);
      await tester.pumpAndSettle();
      expect(tester.widget<DropdownButton<bool>>(privacy).value, isTrue);
      final save = find.widgetWithText(FilledButton, 'Lưu công khai');
      await tester.ensureVisible(save);
      expect(tester.widget<FilledButton>(save).onPressed, isNotNull);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(savedFields, unorderedEquals(['displayName', 'city', 'bio']));
      expect(tester.widget<FilledButton>(save).onPressed, isNull);
      expect(find.text('Món Việt'), findsOneWidget);

      await tester.ensureVisible(privacy);
      await tester.tap(privacy);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Riêng tư').hitTestable().last);
      await tester.pumpAndSettle();
      expect(tester.widget<DropdownButton<bool>>(privacy).value, isFalse);
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(savedFields, unorderedEquals(['displayName', 'city']));
      expect(tester.widget<FilledButton>(save).onPressed, isNull);
    },
  );
}

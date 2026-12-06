import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/core/failure/app_failure.dart';
import 'package:tomateto/core/transport/transport_response.dart';
import 'package:tomateto/features/compose/post_editor_controller.dart';
import 'package:tomateto/repositories/content_repository.dart';

import 'content_test.dart' show FakeGateway, fixture;

class RecoverableGateway implements ContentGateway {
  int uploads = 0, writes = 0;
  bool failUpload = false;
  AppFailure? rejection;
  JsonMap? lastInput;

  @override
  Future<JsonMap> upload(Uint8List bytes, String name) async {
    uploads++;
    if (failUpload) throw const FormatException('upload failed');
    return {'uploadId': 'ticket-$uploads'};
  }

  @override
  Future<PostData> create(JsonMap input) async {
    writes++;
    lastInput = input;
    if (rejection != null) throw ContentFailure(rejection!);
    return fixture('1');
  }

  @override
  Future<PostData> update(String id, JsonMap input) => create(input);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  test('unchanged restaurant uses its ID without rewriting its name', () async {
    final gateway = FakeGateway();
    final editor = PostEditorController(
      gateway,
      post: PostData({
        ...fixture('1').json,
        'restaurant': <String, Object?>{'id': '8', 'name': 'Existing place'},
      }),
    );
    addTearDown(editor.dispose);
    await editor.submit({
      'restaurantName': ' Existing place ',
      'caption': 'new',
    });
    expect(gateway.lastUpdate!['restaurantId'], '8');
    expect(gateway.lastUpdate!.containsKey('restaurantName'), isFalse);
    await editor.submit({'restaurantName': 'Another place'});
    expect(gateway.lastUpdate!['restaurantName'], 'Another place');
    expect(gateway.lastUpdate!.containsKey('restaurantId'), isFalse);
    await editor.submit({
      'restaurantName': 'Existing place',
      'restaurantId': '9',
    });
    expect(gateway.lastUpdate!['restaurantId'], '9');
  });

  for (final code in ['IMAGE_EXPIRED', 'IMAGE_PURPOSE', 'IMAGE_INVALID']) {
    test(
      '$code retries only the rejected new image after explicit action',
      () async {
        final gateway = RecoverableGateway();
        final editor = PostEditorController(gateway);
        addTearDown(editor.dispose);
        await editor.add(Uint8List.fromList([1]), 'a.png');
        await editor.add(Uint8List.fromList([2]), 'b.png');
        gateway.rejection = AppFailure(
          FailureKind.validation,
          fieldErrors: {'images.0': code},
        );
        expect(await editor.submit({'caption': 'kept'}), isNull);
        expect(editor.images.first.uploadId, isNull);
        expect(editor.images.first.failed, isTrue);
        expect(editor.images.first.errorCode, code);
        expect(editor.images.last.uploadId, 'ticket-2');
        expect(editor.canSubmit, isFalse);
        await editor.submit({'caption': 'kept'});
        expect(gateway.writes, 1);
        expect(gateway.uploads, 2);
        await editor.upload(editor.images.first);
        expect(editor.canSubmit, isTrue);
        expect(editor.images.first.uploadId, 'ticket-3');
        expect(editor.images.last.uploadId, 'ticket-2');
        gateway.rejection = null;
        expect(await editor.submit({'caption': 'kept'}), isNotNull);
        final images = gateway.lastInput!['images']! as List<Object?>;
        expect((images[0]! as JsonMap)['uploadId'], 'ticket-3');
        expect((images[1]! as JsonMap)['uploadId'], 'ticket-2');
        expect(gateway.lastInput!['caption'], 'kept');
        expect(gateway.writes, 2);
      },
    );
  }

  test(
    'edit preserves old image IDs and failed re-upload cannot reuse ticket',
    () async {
      final gateway = RecoverableGateway();
      final editor = PostEditorController(
        gateway,
        post: PostData({
          ...fixture('1').json,
          'images': <Object?>[
            <String, Object?>{'id': '10', 'url': '/media/old', 'position': 0},
          ],
        }),
      );
      addTearDown(editor.dispose);
      await editor.add(Uint8List.fromList([1]), 'a.png');
      gateway.rejection = AppFailure(
        FailureKind.validation,
        fieldErrors: {'input.images[1].uploadId': 'IMAGE_EXPIRED'},
      );
      await editor.submit({});
      expect(editor.images.first.imageId, '10');
      expect(editor.images.last.failed, isTrue);
      gateway.failUpload = true;
      await editor.upload(editor.images.last);
      expect(editor.images.last.uploadId, isNull);
      expect(editor.canSubmit, isFalse);
      await editor.upload(editor.images.first);
      expect(gateway.uploads, 2);
      editor.remove(editor.images.last);
      expect(editor.canSubmit, isTrue);
    },
  );

  test(
    'unknown write result retains tickets and prevents all retries',
    () async {
      final gateway = RecoverableGateway();
      final editor = PostEditorController(gateway);
      addTearDown(editor.dispose);
      await editor.add(Uint8List.fromList([1]), 'a.png');
      gateway.rejection = AppFailure(
        FailureKind.outcomeUnknown,
        fieldErrors: {'images.0': 'IMAGE_EXPIRED'},
      );
      await editor.submit({});
      expect(editor.images.first.uploadId, 'ticket-1');
      expect(editor.images.first.failed, isFalse);
      await editor.upload(editor.images.first);
      await editor.submit({});
      expect(gateway.uploads, 1);
      expect(gateway.writes, 1);
    },
  );
}

import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/transport/transport_response.dart';
import '../../repositories/content_repository.dart';

final class UploadDraft {
  UploadDraft(this.bytes, this.name);
  final Uint8List bytes;
  final String name;
  String? uploadId;
  String? imageId, url;
  bool busy = false;
  AppFailure? failure;
  String? errorCode;
  bool get failed => failure != null || errorCode != null;

  String get failureMessage => switch (errorCode) {
    'IMAGE_EXPIRED' => 'Ảnh đã hết hạn chờ đăng. Hãy tải lại ảnh này.',
    'IMAGE_PURPOSE' => 'Ảnh chưa đúng mục đích bài viết. Hãy tải lại ảnh này.',
    _ => 'Chưa tải được ảnh. Hãy thử tải lại ảnh này.',
  };
}

class PostEditorController extends ChangeNotifier {
  PostEditorController(this.gateway, {PostData? post}) {
    if (post != null) startEdit(post);
  }
  final ContentGateway gateway;
  PostData? editing;
  JsonMap initialFields = {};
  final List<UploadDraft> images = [];
  bool busy = false, outcomeUnknown = false;
  bool checkingPosts = false;
  bool checkFailed = false;
  List<PostData>? possibleMatches;
  AppFailure? failure;
  bool _disposed = false;

  bool get canSubmit =>
      !busy &&
      !outcomeUnknown &&
      images.every(
        (image) =>
            !image.busy &&
            !image.failed &&
            ((image.uploadId == null) != (image.imageId == null)),
      );

  void startCreate([JsonMap? draft]) {
    editing = null;
    images.clear();
    initialFields = {...?draft};
    outcomeUnknown = false;
    emit();
  }

  void startEdit(PostData post) {
    editing = post;
    initialFields = {...post.json};
    images.clear();
    for (final image in post.images) {
      images.add(
        UploadDraft(Uint8List(0), '')
          ..imageId = image['id']! as String
          ..url = image['url']! as String,
      );
    }
    outcomeUnknown = false;
    emit();
  }

  void move(int from, int to) {
    if (busy || outcomeUnknown || to < 0 || to >= images.length) return;
    final image = images.removeAt(from);
    images.insert(to, image);
    emit();
  }

  void emit() {
    if (!_disposed) notifyListeners();
  }

  Future<void> add(Uint8List bytes, String name) async {
    if (images.length >= 5 || busy || outcomeUnknown) return;
    final image = UploadDraft(bytes, name);
    images.add(image);
    await upload(image);
  }

  Future<void> upload(UploadDraft image) async {
    if (image.imageId != null ||
        !images.contains(image) ||
        image.busy ||
        busy ||
        outcomeUnknown) {
      return;
    }
    image.busy = true;
    image.failure = null;
    image.uploadId = null;
    image.errorCode = null;
    emit();
    try {
      final result = await gateway.upload(image.bytes, image.name);
      image.uploadId = result['uploadId']! as String;
    } on ContentFailure catch (error) {
      image.failure = error.failure;
    } on Exception {
      image.failure = AppFailure(FailureKind.serviceUnavailable);
    } finally {
      image.busy = false;
      emit();
    }
  }

  void remove(UploadDraft image) {
    if (!busy && !outcomeUnknown) {
      images.remove(image);
      emit();
    }
  }

  // A downstream read can fail after createPost has already committed.
  // A similar recent post is evidence for the author, not a unique receipt.
  Future<void> checkRecentPosts(String name, String caption) async {
    if (!outcomeUnknown || editing != null || checkingPosts || busy) return;
    checkingPosts = true;
    checkFailed = false;
    possibleMatches = null;
    emit();
    try {
      final page = await gateway.myPosts();
      possibleMatches = page.posts
          .where(
            (post) =>
                post.dishName.trim() == name && post.caption.trim() == caption,
          )
          .toList();
    } on Exception {
      checkFailed = true;
    } finally {
      checkingPosts = false;
      emit();
    }
  }

  bool get canConfirmResend =>
      outcomeUnknown &&
      editing == null &&
      !busy &&
      !checkingPosts &&
      (possibleMatches != null || checkFailed);

  Future<PostData?> submit(
    JsonMap fields, {
    bool confirmedResend = false,
  }) async {
    if (confirmedResend) {
      if (!canConfirmResend) return null;
      outcomeUnknown = false;
    }
    if (!canSubmit) {
      if (!busy && !outcomeUnknown) {
        failure = AppFailure(FailureKind.validation);
        emit();
      }
      return null;
    }
    busy = true;
    possibleMatches = null;
    checkFailed = false;
    failure = null;
    emit();
    try {
      final input = <String, Object?>{
        ...fields,
        'images': [
          for (var i = 0; i < images.length; i++)
            {
              if (images[i].imageId != null)
                'imageId': images[i].imageId
              else
                'uploadId': images[i].uploadId,
              'position': i,
            },
        ],
      };
      final restaurant = editing?.json['restaurant'];
      final restaurantName = input['restaurantName'];
      if (restaurant is JsonMap &&
          restaurant['id'] is String &&
          restaurant['name'] is String &&
          restaurantName is String &&
          restaurantName.trim() == (restaurant['name']! as String).trim() &&
          (input['restaurantId'] == null ||
              input['restaurantId'] == restaurant['id'])) {
        input['restaurantId'] = restaurant['id'];
        input.remove('restaurantName');
      }
      return editing == null
          ? await gateway.create(input)
          : await gateway.update(editing!.id, input);
    } on ContentFailure catch (error) {
      failure = error.failure;
      outcomeUnknown =
          failure!.kind == FailureKind.outcomeUnknown ||
          (editing == null && failure!.kind == FailureKind.serviceUnavailable);
      if (failure!.kind == FailureKind.validation) {
        for (final entry in failure!.fieldErrors.entries) {
          final match = RegExp(
            r'^(?:input\.)?images(?:\.(\d+)|\[(\d+)\])(?:\.uploadId)?$',
          ).firstMatch(entry.key);
          if (match == null ||
              !const {
                'IMAGE_EXPIRED',
                'IMAGE_PURPOSE',
                'IMAGE_INVALID',
              }.contains(entry.value)) {
            continue;
          }
          final index = int.parse(match.group(1) ?? match.group(2)!);
          if (index >= images.length || images[index].imageId != null) continue;
          images[index]
            ..uploadId = null
            ..failure = AppFailure(FailureKind.validation, apiCode: entry.value)
            ..errorCode = entry.value;
        }
      }
      return null;
    } on Exception {
      // An invalid/missing write response can follow a successful commit.
      outcomeUnknown = true;
      return null;
    } finally {
      busy = false;
      emit();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}

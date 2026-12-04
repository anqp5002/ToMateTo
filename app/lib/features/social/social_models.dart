import '../../core/failure/app_failure.dart';
import '../../core/transport/transport_response.dart';

/// Kết quả trả về của mutation `setLike(postId, liked)` (SPEC S9 mục 3).
final class LikeState {
  const LikeState({
    required this.postId,
    required this.liked,
    required this.likeCount,
  });

  factory LikeState.fromJson(JsonMap json) {
    final Object? postId = json['postId'];
    final Object? liked = json['liked'];
    final Object? likeCount = json['likeCount'];
    if (postId is! String || liked is! bool || likeCount is! int) {
      throw const FormatException('Invalid LikeState payload');
    }
    return LikeState(postId: postId, liked: liked, likeCount: likeCount);
  }

  final String postId;
  final bool liked;
  final int likeCount;
}

/// Kết quả trả về của `savePost` / `removeSavedPost` (SPEC S9 mục 3).
final class SaveState {
  const SaveState({required this.saved, this.collectionId});

  factory SaveState.fromJson(JsonMap json) {
    final Object? saved = json['saved'];
    final Object? collectionId = json['collectionId'];
    if (saved is! bool || (collectionId != null && collectionId is! String)) {
      throw const FormatException('Invalid SaveState payload');
    }
    return SaveState(saved: saved, collectionId: collectionId as String?);
  }

  final bool saved;
  final String? collectionId;
}

/// Thông tin một bộ sưu tập của người dùng (MH-12 / MH-13).
final class CollectionSummary {
  const CollectionSummary({
    required this.id,
    required this.name,
    required this.isDefault,
    required this.itemCount,
  });

  factory CollectionSummary.fromJson(JsonMap json) {
    final Object? id = json['id'];
    final Object? name = json['name'];
    final Object? isDefault = json['isDefault'];
    final Object? itemCount = json['itemCount'];
    if (id is! String ||
        name is! String ||
        isDefault is! bool ||
        itemCount is! int) {
      throw const FormatException('Invalid Collection payload');
    }
    return CollectionSummary(
      id: id,
      name: name,
      isDefault: isDefault,
      itemCount: itemCount,
    );
  }

  final String id;
  final String name;
  final bool isDefault;
  final int itemCount;

  CollectionSummary copyWith({String? name, int? itemCount}) =>
      CollectionSummary(
        id: id,
        name: name ?? this.name,
        isDefault: isDefault,
        itemCount: itemCount ?? this.itemCount,
      );
}

/// Tóm tắt một bài viết trong `collectionItems` (SPEC S9 mục 3 `PostSummary`).
final class SocialPostSummary {
  const SocialPostSummary({
    required this.postId,
    required this.authorId,
    required this.authorDisplayName,
    required this.captionExcerpt,
    required this.firstImageUrl,
    required this.likeCount,
    required this.commentCount,
    required this.likedByMe,
    required this.savedByMe,
    required this.createdAt,
  });

  factory SocialPostSummary.fromJson(JsonMap json) {
    final Object? postId = json['postId'];
    final Object? authorId = json['authorId'];
    final Object? authorDisplayName = json['authorDisplayName'];
    final Object? captionExcerpt = json['captionExcerpt'];
    final Object? firstImageUrl = json['firstImageUrl'];
    final Object? likeCount = json['likeCount'];
    final Object? commentCount = json['commentCount'];
    final Object? likedByMe = json['likedByMe'];
    final Object? savedByMe = json['savedByMe'];
    final Object? createdAt = json['createdAt'];
    if (postId is! String ||
        authorId is! String ||
        (authorDisplayName != null && authorDisplayName is! String) ||
        (captionExcerpt != null && captionExcerpt is! String) ||
        (firstImageUrl != null && firstImageUrl is! String) ||
        likeCount is! int ||
        commentCount is! int ||
        likedByMe is! bool ||
        savedByMe is! bool ||
        createdAt is! String) {
      throw const FormatException('Invalid PostSummary payload');
    }
    return SocialPostSummary(
      postId: postId,
      authorId: authorId,
      authorDisplayName: authorDisplayName as String?,
      captionExcerpt: captionExcerpt as String?,
      firstImageUrl: firstImageUrl as String?,
      likeCount: likeCount,
      commentCount: commentCount,
      likedByMe: likedByMe,
      savedByMe: savedByMe,
      createdAt: DateTime.parse(createdAt),
    );
  }

  final String postId;
  final String authorId;
  final String? authorDisplayName;
  final String? captionExcerpt;
  final String? firstImageUrl;
  final int likeCount;
  final int commentCount;
  final bool likedByMe;
  final bool savedByMe;
  final DateTime createdAt;
}

/// Ánh xạ `AppFailure` sang thông điệp tiếng Việt theo DOC `7.2-A_xu_ly_loi_frontend.md`.
abstract final class SocialErrorMessages {
  static String forLike(AppFailure failure) => switch (failure.kind) {
    FailureKind.unauthenticated => 'Phiên đã hết. Vui lòng đăng nhập lại.',
    FailureKind.notFound ||
    FailureKind.notAvailable => 'Nội dung này không còn khả dụng.',
    FailureKind.forbidden => 'Bạn không có quyền thực hiện thao tác này.',
    FailureKind.rateLimited => 'Bạn thao tác quá nhanh. Vui lòng thử lại sau.',
    _ => 'Chưa thích được bài. Vui lòng thử lại.',
  };

  static String forSave(AppFailure failure) => switch (failure.kind) {
    FailureKind.unauthenticated => 'Phiên đã hết. Vui lòng đăng nhập lại.',
    FailureKind.notFound ||
    FailureKind.notAvailable => 'Nội dung này không còn khả dụng.',
    FailureKind.forbidden => 'Bạn không có quyền thực hiện thao tác này.',
    FailureKind.rateLimited => 'Bạn thao tác quá nhanh. Vui lòng thử lại sau.',
    _ => 'Chưa lưu được bài. Vui lòng thử lại.',
  };

  static String forCollectionMutation(
    AppFailure failure, {
    bool isDeleteDefault = false,
  }) => switch (failure.kind) {
    FailureKind.unauthenticated => 'Phiên đã hết. Vui lòng đăng nhập lại.',
    FailureKind.forbidden when isDeleteDefault =>
      'Không thể xoá bộ sưu tập mặc định.',
    FailureKind.forbidden => 'Bạn không có quyền thực hiện thao tác này.',
    FailureKind.notFound ||
    FailureKind.notAvailable => 'Nội dung này không còn khả dụng.',
    FailureKind.validation => switch (failure.fieldErrors['name']) {
      'DUPLICATE' => 'Tên bộ sưu tập đã tồn tại.',
      'REQUIRED' => 'Tên bộ sưu tập không được để trống.',
      _ => 'Dữ liệu chưa hợp lệ. Vui lòng kiểm tra lại.',
    },
    FailureKind.rateLimited => 'Bạn thao tác quá nhanh. Vui lòng thử lại sau.',
    FailureKind.internalError =>
      'Hệ thống đang gặp sự cố. Vui lòng thử lại sau.',
    _ => 'Chưa lưu được thay đổi. Vui lòng thử lại.',
  };

  static String forListLoad(AppFailure failure) => switch (failure.kind) {
    FailureKind.unauthenticated => 'Phiên đã hết. Vui lòng đăng nhập lại.',
    FailureKind.notFound ||
    FailureKind.notAvailable => 'Nội dung này không còn khả dụng.',
    FailureKind.forbidden => 'Bạn không có quyền thực hiện thao tác này.',
    FailureKind.validation
        when failure.fieldErrors['page.after'] == 'CURSOR_INVALID' =>
      'Không thể tải trang tiếp. Vui lòng tải lại.',
    FailureKind.validation
        when failure.fieldErrors['page.first'] == 'PAGE_SIZE_INVALID' =>
      'Số lượng mục mỗi trang không hợp lệ.',
    _ => 'Chưa tải được dữ liệu.',
  };
}

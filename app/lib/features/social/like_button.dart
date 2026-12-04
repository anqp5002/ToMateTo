import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import 'social_models.dart';
import 'social_repository.dart';

/// Controller giữ trạng thái thích lạc quan cho một bài viết (WP43-S9.1).
///
/// Luôn gửi **trạng thái mong muốn** (`setLike(postId, liked)`), không gửi toggle;
/// rollback về trạng thái đã xác nhận và mở khoá `isSubmitting` ngay khi lỗi.
final class LikeController extends ChangeNotifier {
  LikeController({
    required this._repository,
    required this.postId,
    required bool initialLiked,
    required int initialLikeCount,
  }) : _liked = initialLiked,
       _likeCount = initialLikeCount;

  final SocialRepository _repository;
  final String postId;

  bool _liked;
  int _likeCount;
  bool _isSubmitting = false;
  AppFailure? _lastFailure;
  bool _disposed = false;

  bool get liked => _liked;
  int get likeCount => _likeCount;
  bool get isSubmitting => _isSubmitting;
  AppFailure? get lastFailure => _lastFailure;

  /// Đặt trạng thái thích mong muốn (`targetLiked`); trả `AppFailure` nếu thất bại.
  Future<AppFailure?> setLiked(bool targetLiked) async {
    if (_isSubmitting || _disposed) {
      return null;
    }

    final bool previousLiked = _liked;
    final int previousCount = _likeCount;

    _isSubmitting = true;
    _lastFailure = null;
    if (targetLiked != previousLiked) {
      _liked = targetLiked;
      _likeCount = math.max(0, previousCount + (targetLiked ? 1 : -1));
    }
    notifyListeners();

    try {
      final Result<LikeState> result = await _repository.setLike(
        postId: postId,
        liked: targetLiked,
      );
      if (_disposed) {
        return null;
      }
      switch (result) {
        case Success<LikeState>(:final value):
          _liked = value.liked;
          _likeCount = value.likeCount;
          _lastFailure = null;
          _isSubmitting = false;
          notifyListeners();
          return null;
        case Failure<LikeState>(:final failure):
          _liked = previousLiked;
          _likeCount = previousCount;
          _lastFailure = failure;
          _isSubmitting = false;
          notifyListeners();
          return failure;
      }
    } on Exception {
      if (!_disposed) {
        _liked = previousLiked;
        _likeCount = previousCount;
        _lastFailure = AppFailure(FailureKind.outcomeUnknown);
        _isSubmitting = false;
        notifyListeners();
      }
      return _lastFailure;
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}

/// Nút Thích trên thẻ bài / chi tiết bài (WP43-S9.1, TC-FE-1301).
final class LikeButton extends StatelessWidget {
  const LikeButton({required this.controller, this.onAuthRequired, super.key});

  final LikeController controller;
  final VoidCallback? onAuthRequired;

  Future<void> _handleTap(BuildContext context) async {
    final bool desired = !controller.liked;
    final AppFailure? failure = await controller.setLiked(desired);
    if (failure == null || !context.mounted) {
      return;
    }
    if (failure.kind == FailureKind.unauthenticated && onAuthRequired != null) {
      onAuthRequired!();
    }
    final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(
      context,
    );
    messenger?.hideCurrentSnackBar();
    messenger?.showSnackBar(
      SnackBar(
        content: Text(SocialErrorMessages.forLike(failure)),
        backgroundColor: AppTokens.error,
      ),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (BuildContext context, Widget? child) {
      final bool isLiked = controller.liked;
      final bool busy = controller.isSubmitting;
      return Semantics(
        button: true,
        label: isLiked ? 'Bỏ thích bài viết' : 'Thích bài viết',
        child: InkWell(
          key: const Key('like_button'),
          borderRadius: BorderRadius.circular(AppTokens.chipRadius),
          onTap: busy ? null : () => _handleTap(context),
          child: ConstrainedBox(
            constraints: const BoxConstraints(
              minWidth: AppTokens.minTouch,
              minHeight: AppTokens.minTouch,
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: AppTokens.space8,
                vertical: AppTokens.space4,
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  Icon(
                    isLiked ? Icons.favorite : Icons.favorite_border,
                    color: isLiked ? AppTokens.brand : AppTokens.muted,
                    size: 22,
                  ),
                  const SizedBox(width: AppTokens.space4),
                  Text(
                    '${controller.likeCount}',
                    key: const Key('like_count_text'),
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: isLiked ? AppTokens.brand : AppTokens.ink,
                      fontWeight: isLiked ? FontWeight.w600 : FontWeight.w400,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
    },
  );
}

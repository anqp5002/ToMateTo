import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import 'post_action.dart';
import '../../core/theme/app_tokens.dart';
import 'social_models.dart';
import 'social_repository.dart';

final class LikeController extends PostActionController<LikeState> {
  LikeController({
    required SocialRepository repository,
    required String postId,
    required bool initialLiked,
    required int initialLikeCount,
  }) : _repository = repository,
       super(
         repository.likes,
         postId,
         LikeState(
           postId: postId,
           liked: initialLiked,
           likeCount: initialLikeCount,
         ),
       );

  final SocialRepository _repository;
  @override
  Future<Result<LikeState>> readBack() =>
      _repository.reconciliation.run(() => _repository.readLike(postId));

  bool get liked => value.liked;
  int get likeCount => value.likeCount;

  Future<AppFailure?> setLiked(bool targetLiked) {
    final delta = targetLiked == liked ? 0 : (targetLiked ? 1 : -1);
    return submit(
      LikeState(
        postId: postId,
        liked: targetLiked,
        likeCount: math.max(0, likeCount + delta),
      ),
      () => _repository.setLike(postId: postId, liked: targetLiked),
    );
  }
}

/// Nút Thích trên thẻ bài / chi tiết bài (WP43-S9.1, TC-FE-1301).
final class LikeButton extends StatelessWidget {
  const LikeButton({
    required this.controller,
    this.onAuthRequired,
    this.requiresLogin = false,
    super.key,
  });

  final LikeController controller;
  final VoidCallback? onAuthRequired;
  final bool requiresLogin;

  Future<void> _handleTap(BuildContext context) async {
    if (requiresLogin) {
      onAuthRequired?.call();
      return;
    }
    if (controller.isSubmitting) return;
    final bool desired = !controller.liked;
    final AppFailure? failure = controller.stale
        ? await controller.refresh()
        : await controller.setLiked(desired);
    if (failure == null || !context.mounted) {
      return;
    }
    if (failure.kind == FailureKind.unauthenticated && onAuthRequired != null) {
      onAuthRequired!();
    }
    if (!context.mounted) return;
    final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(
      context,
    );
    messenger?.hideCurrentSnackBar();
    messenger?.showSnackBar(
      SnackBar(
        content: Text(
          controller.stale
              ? 'Chưa xác nhận lượt thích. Bấm để kiểm tra lại.'
              : controller.reconciled
              ? 'Đã tải lại lượt thích từ máy chủ.'
              : SocialErrorMessages.forLike(failure),
        ),
        action: controller.stale
            ? SnackBarAction(
                label: 'Để sau',
                onPressed: controller.dismissStale,
              )
            : null,
        backgroundColor: controller.reconciled ? null : AppTokens.error,
      ),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (BuildContext context, Widget? child) {
      final bool isLiked = controller.liked;
      final bool busy = controller.isSubmitting;
      final deferred = controller.unverified && !controller.stale;
      const warning = 'Chưa xác nhận với máy chủ';
      return Tooltip(
        message: deferred ? warning : '',
        excludeFromSemantics: true,
        child: Semantics(
          hint: deferred ? warning : null,
          button: true,
          toggled: controller.unverified ? null : isLiked,
          enabled: !busy,
          label: controller.stale
              ? 'Kiểm tra lại lượt thích'
              : isLiked
              ? 'Bỏ thích bài viết'
              : 'Thích bài viết',
          child: InkWell(
            key: const Key('like_button'),
            hoverColor: AppTokens.errorBackground,
            focusColor: AppTokens.focus.withValues(alpha: 0.16),
            borderRadius: BorderRadius.circular(AppTokens.chipRadius),
            onTap: busy ? null : () => _handleTap(context),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppTokens.space8,
                  vertical: AppTokens.space4,
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    Icon(
                      controller.stale
                          ? Icons.refresh
                          : deferred
                          ? Icons.schedule
                          : isLiked
                          ? Icons.favorite
                          : Icons.favorite_border,
                      color: deferred
                          ? AppTokens.muted
                          : isLiked
                          ? AppTokens.brand
                          : AppTokens.muted,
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
        ),
      );
    },
  );
}

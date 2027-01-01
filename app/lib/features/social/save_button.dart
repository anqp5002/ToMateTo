import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart' as core;
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/async_feedback.dart';
import 'post_action.dart';
import 'social_models.dart';
import 'social_repository.dart';

final class SaveController extends PostActionController<SaveState> {
  SaveController({
    required this.repository,
    required String postId,
    required bool initialSaved,
    String? initialCollectionId,
  }) : super(
         repository.saves,
         postId,
         SaveState(saved: initialSaved, collectionId: initialCollectionId),
       );

  final SocialRepository repository;
  bool get saved => value.saved;
  String? get collectionId => value.collectionId;

  Future<AppFailure?> saveToCollection({String? collectionId}) =>
      submit(SaveState(saved: true, collectionId: collectionId), () async {
        final result = await repository.savePost(
          postId: postId,
          collectionId: collectionId,
        );
        if (result case Success<SaveState>(:final value)) {
          if (!value.saved ||
              (collectionId != null &&
                  value.collectionId != null &&
                  value.collectionId != collectionId)) {
            return Result.failed(AppFailure(FailureKind.outcomeUnknown));
          }
          if (value.collectionId == null) {
            if (collectionId != null) {
              return Result.success(
                SaveState(saved: true, collectionId: collectionId),
              );
            }
            return result;
          }
        }
        return result;
      }, needsRead: (state) => state.collectionId == null);

  @override
  Future<Result<SaveState>> readBack() async {
    final result = await repository.reconciliation.run(
      () => repository.savedCollection(postId: postId),
    );
    return switch (result) {
      Success<CollectionSummary?>(:final value) => Result.success(
        SaveState(saved: value != null, collectionId: value?.id),
      ),
      Failure<CollectionSummary?>(:final failure) => Result.failed(failure),
    };
  }

  // removeSavedPost only describes the targeted collection. Another one
  // may still contain this post.
  Future<AppFailure?> removeSaved({String? collectionId}) => submit(
    const SaveState(saved: false),
    () =>
        repository.removeSavedPost(postId: postId, collectionId: collectionId),
    needsRead: (_) => true,
  );
}

/// Nút Lưu trên thẻ bài / chi tiết bài, mở sheet chọn bộ sưu tập (FE-SQ07).
final class SaveButton extends StatelessWidget {
  const SaveButton({
    required this.controller,
    this.onAuthRequired,
    this.onViewCollection,
    this.onSaveChanged,
    this.requiresLogin = false,
    super.key,
  });

  final SaveController controller;
  final VoidCallback? onAuthRequired;
  final ValueChanged<String>? onViewCollection;
  final ValueChanged<bool>? onSaveChanged;
  final bool requiresLogin;

  Future<void> _openPicker(BuildContext context) async {
    if (requiresLogin) {
      onAuthRequired?.call();
      return;
    }
    if (controller.isSubmitting) return;
    if (controller.stale) {
      final failure = await controller.refresh();
      if (!context.mounted) return;
      if (failure?.kind == FailureKind.unauthenticated) {
        onAuthRequired?.call();
      } else if (failure != null) {
        ScaffoldMessenger.maybeOf(context)?.showSnackBar(
          SnackBar(
            content: Text(
              controller.stale
                  ? 'Chưa kiểm tra được trạng thái lưu.'
                  : SocialErrorMessages.forSave(failure),
            ),
            action: controller.stale
                ? SnackBarAction(
                    label: 'Để sau',
                    onPressed: controller.dismissStale,
                  )
                : null,
          ),
        );
      }
      return;
    }
    final _SheetChoice? choice = await showModalBottomSheet<_SheetChoice>(
      context: context,
      builder: (BuildContext sheetContext) => _CollectionPickerSheet(
        repository: controller.repository,
        isCurrentlySaved: controller.saved,
        savedId: controller.collectionId,
        postId: controller.postId,
        onAuthRequired: onAuthRequired,
      ),
    );
    if (choice == null || !context.mounted || controller.isSubmitting) {
      return;
    }
    final AppFailure? failure = choice.remove
        ? await controller.removeSaved(collectionId: choice.collectionId)
        : await controller.saveToCollection(collectionId: choice.collectionId);
    if (!context.mounted) {
      return;
    }
    if (failure == null && !controller.stale) {
      onSaveChanged?.call(controller.saved);
    }
    final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(
      context,
    );
    messenger?.hideCurrentSnackBar();
    if (failure != null) {
      if (failure.kind == FailureKind.unauthenticated &&
          onAuthRequired != null) {
        onAuthRequired!();
      }
      messenger?.showSnackBar(
        SnackBar(
          content: Text(
            controller.reconciled || controller.stale
                ? (controller.stale
                      ? 'Chưa xác nhận trạng thái lưu. Bấm để kiểm tra lại.'
                      : 'Đã tải lại trạng thái lưu. Hãy kiểm tra bộ sưu tập.')
                : SocialErrorMessages.forSave(failure),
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
      return;
    }
    if (!choice.remove && !controller.saved) {
      messenger?.showSnackBar(
        const SnackBar(content: Text('Chưa xác nhận được bộ đã lưu.')),
      );
      return;
    }
    final String? savedId = controller.collectionId;
    messenger?.showSnackBar(
      SnackBar(
        duration: const Duration(seconds: 3),
        persist: false,
        content: Text(
          choice.remove ? 'Đã bỏ lưu khỏi bộ sưu tập.' : 'Đã lưu bài viết.',
        ),
        action: savedId != null && onViewCollection != null
            ? SnackBarAction(
                label: 'Xem bộ sưu tập',
                onPressed: () {
                  messenger.hideCurrentSnackBar();
                  onViewCollection!(savedId);
                },
              )
            : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (BuildContext context, Widget? child) {
      final bool isSaved = controller.saved;
      final bool busy = controller.isSubmitting;
      final deferred = controller.unverified && !controller.stale;
      const warning = 'Chưa xác nhận với máy chủ';
      return Tooltip(
        message: deferred ? warning : '',
        excludeFromSemantics: true,
        child: Semantics(
          hint: deferred ? warning : null,
          button: true,
          toggled: controller.unverified ? null : isSaved,
          enabled: !busy,
          label: controller.stale
              ? 'Kiểm tra lại trạng thái lưu'
              : isSaved
              ? 'Đã lưu bài viết'
              : 'Lưu bài viết',
          child: InkWell(
            key: const Key('save_button'),
            hoverColor: AppTokens.errorBackground,
            focusColor: AppTokens.focus.withValues(alpha: 0.16),
            borderRadius: BorderRadius.circular(AppTokens.chipRadius),
            onTap: busy ? null : () => _openPicker(context),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppTokens.space8,
                  vertical: AppTokens.space4,
                ),
                child: Icon(
                  controller.stale
                      ? Icons.refresh
                      : deferred
                      ? Icons.schedule
                      : isSaved
                      ? Icons.bookmark
                      : Icons.bookmark_border,
                  color: deferred
                      ? AppTokens.muted
                      : isSaved
                      ? AppTokens.brand
                      : AppTokens.muted,
                  size: 22,
                ),
              ),
            ),
          ),
        ),
      );
    },
  );
}

final class _SheetChoice {
  const _SheetChoice.save(this.collectionId) : remove = false;
  const _SheetChoice.removeItem(this.collectionId) : remove = true;

  final String? collectionId;
  final bool remove;
}

final class _CollectionPickerSheet extends StatefulWidget {
  const _CollectionPickerSheet({
    required this.repository,
    required this.isCurrentlySaved,
    this.savedId,
    required this.postId,
    this.onAuthRequired,
  });

  final SocialRepository repository;
  final bool isCurrentlySaved;
  final String? savedId;
  final String postId;
  final VoidCallback? onAuthRequired;

  @override
  State<_CollectionPickerSheet> createState() => _CollectionPickerSheetState();
}

final class _CollectionPickerSheetState extends State<_CollectionPickerSheet> {
  bool _loading = true;
  String? _next;
  late String? _savedId = widget.savedId;
  bool _resolved = false;
  AppFailure? _failure;
  List<CollectionSummary> _collections = const <CollectionSummary>[];

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _failure = null;
    });
    if (!_resolved && widget.isCurrentlySaved && _savedId == null) {
      final saved = await widget.repository.savedCollection(
        postId: widget.postId,
      );
      if (!mounted) return;
      if (saved case Failure<CollectionSummary?>(:final failure)) {
        setState(() {
          _loading = false;
          _failure = failure;
        });
        return;
      }
      _savedId = (saved as Success<CollectionSummary?>).value?.id;
      _resolved = true;
    }
    final cursor = _next;
    final Result<core.Page<CollectionSummary>> result = await widget.repository
        .myCollections(
          page: cursor == null
              ? PageRequest.first(50)
              : PageRequest.next(cursor, 50),
        );
    if (!mounted) {
      return;
    }
    switch (result) {
      case Success<core.Page<CollectionSummary>>(:final value):
        setState(() {
          _collections = {
            for (final c in [..._collections, ...value.items]) c.id: c,
          }.values.toList();
          _next = value.hasMore && value.nextCursor != cursor
              ? value.nextCursor
              : null;
          _loading = false;
        });
      case Failure<core.Page<CollectionSummary>>(:final failure):
        setState(() {
          _failure = failure;
          _loading = false;
        });
    }
  }

  @override
  Widget build(BuildContext context) {
    final AppFailure? failure = _failure;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(AppTokens.space16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Lưu vào bộ sưu tập',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                IconButton(
                  tooltip: 'Đóng',
                  style: IconButton.styleFrom(
                    minimumSize: const Size.square(48),
                  ),
                  onPressed: () => Navigator.of(context).pop(),
                  icon: const Icon(Icons.close),
                ),
              ],
            ),
            const SizedBox(height: AppTokens.space12),
            if (_loading)
              const SizedBox(
                height: 120,
                child: AsyncFeedback(phase: FeedbackPhase.loading),
              )
            else if (failure != null)
              if (failure.kind == FailureKind.unauthenticated)
                Column(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    Text(SocialErrorMessages.forSave(failure)),
                    const SizedBox(height: AppTokens.space12),
                    FilledButton(
                      onPressed: () {
                        Navigator.of(context).pop();
                        widget.onAuthRequired?.call();
                      },
                      child: const Text('Đăng nhập'),
                    ),
                  ],
                )
              else
                SizedBox(
                  height: 140,
                  child: AsyncFeedback(
                    phase: FeedbackPhase.error,
                    onRetry: _load,
                  ),
                )
            else ...<Widget>[
              if (_collections.isEmpty)
                ListTile(
                  leading: const Icon(Icons.bookmark_border),
                  title: const Text('Đã lưu'),
                  subtitle: const Text('Bộ sưu tập mặc định'),
                  onTap: () =>
                      Navigator.of(context).pop(const _SheetChoice.save(null)),
                )
              else
                Flexible(
                  child: ListView.builder(
                    shrinkWrap: true,
                    itemCount: _collections.length,
                    itemBuilder: (BuildContext context, int index) {
                      final CollectionSummary col = _collections[index];
                      return ListTile(
                        leading: Icon(
                          col.isDefault
                              ? Icons.bookmark
                              : Icons.collections_bookmark_outlined,
                          color: AppTokens.brand,
                        ),
                        selected: col.id == _savedId,
                        title: Text(col.name),
                        subtitle: Text('${col.itemCount} bài viết'),
                        onTap: () => Navigator.of(
                          context,
                        ).pop(_SheetChoice.save(col.isDefault ? null : col.id)),
                      );
                    },
                  ),
                ),
              if (_next != null)
                TextButton(
                  onPressed: _load,
                  child: const Text('Tải thêm bộ sưu tập'),
                ),
              if (_savedId != null)
                TextButton.icon(
                  onPressed: () =>
                      Navigator.of(context)
                          .pop(_SheetChoice.removeItem(_savedId)),
                  icon: const Icon(Icons.bookmark_remove_outlined),
                  label: Text(
                    'Bỏ lưu khỏi ${_collections.where((c) => c.id == _savedId).firstOrNull?.name ?? "bộ đã lưu"}',
                  ),
                ),
            ],
          ],
        ),
      ),
    );
  }
}

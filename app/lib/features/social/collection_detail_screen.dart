import 'dart:async';

import 'package:flutter/material.dart';

import '../../shared/widgets/brand_header.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart' as core;
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/state/list_state.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/async_feedback.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import 'save_button.dart';
import 'social_models.dart';
import 'social_repository.dart';

/// Controller cho màn chi tiết bộ sưu tập MH-13 (WP43-S9.2).
final class CollectionDetailController extends ChangeNotifier {
  CollectionDetailController({
    required this._repository,
    required this._collection,
  });

  final SocialRepository _repository;
  CollectionSummary _collection;
  ListState<SocialPostSummary> _state = ListState<SocialPostSummary>();
  bool _mutating = false;
  bool _disposed = false;

  CollectionSummary get collection => _collection;
  ListState<SocialPostSummary> get state => _state;
  bool get isMutating => _mutating;

  Future<void> load() async {
    if (_state.phase == ListPhase.loading || _disposed) {
      return;
    }
    final int generation = _state.generation + 1;
    _state = _state.copyWith(
      phase: ListPhase.loading,
      generation: generation,
      clearFailure: true,
    );
    notifyListeners();

    final Result<core.Page<SocialPostSummary>> result = await _repository
        .collectionItems(
          collectionId: _collection.id,
          page: PageRequest.first(20),
        );
    if (_disposed || _state.generation != generation) {
      return;
    }
    _state = switch (result) {
      Success<core.Page<SocialPostSummary>>(:final value) => _state.copyWith(
        items: value.items,
        nextCursor: value.nextCursor,
        hasMore: value.hasMore,
        clearCursor: !value.hasMore,
        phase: value.items.isEmpty ? ListPhase.empty : ListPhase.ready,
        clearFailure: true,
      ),
      Failure<core.Page<SocialPostSummary>>(:final failure) => _state.copyWith(
        phase: ListPhase.error,
        failure: failure,
      ),
    };
    notifyListeners();
  }

  Future<void> loadMore() async {
    final String? cursor = _state.nextCursor;
    if (_mutating ||
        _state.phase != ListPhase.ready ||
        !_state.hasMore ||
        cursor == null ||
        _disposed) {
      return;
    }
    final int generation = _state.generation + 1;
    _state = _state.copyWith(
      phase: ListPhase.loadingMore,
      generation: generation,
      clearFailure: true,
    );
    notifyListeners();

    final Result<core.Page<SocialPostSummary>> result = await _repository
        .collectionItems(
          collectionId: _collection.id,
          page: PageRequest.next(cursor, 20),
        );
    if (_disposed || _state.generation != generation) {
      return;
    }
    _state = switch (result) {
      Success<core.Page<SocialPostSummary>>(:final value) => _state.copyWith(
        items: {
          for (final item in [..._state.items, ...value.items])
            item.postId: item,
        }.values.toList(),
        nextCursor: value.nextCursor,
        hasMore: value.hasMore,
        clearCursor: !value.hasMore,
        phase: ListPhase.ready,
        clearFailure: true,
      ),
      Failure<core.Page<SocialPostSummary>>(:final failure) => _state.copyWith(
        phase: ListPhase.ready,
        failure: failure,
      ),
    };
    notifyListeners();
  }

  Future<AppFailure?> removePost(String postId) async {
    if (_mutating ||
        _disposed ||
        _state.phase == ListPhase.loadingMore ||
        !_state.items.any((p) => p.postId == postId)) {
      return AppFailure(FailureKind.conflict);
    }
    _mutating = true;
    notifyListeners();

    final id = _collection.isDefault ? null : _collection.id;
    final Result<SaveState> result;
    if (_repository.saves.containsKey(postId)) {
      final shared = SaveController(
        repository: _repository,
        postId: postId,
        initialSaved: true,
      );
      try {
        final failure = await shared.removeSaved(collectionId: id);
        result = failure == null
            ? Result.success(shared.value)
            : Result.failed(failure);
      } finally {
        shared.dispose();
      }
    } else {
      result = await _repository.removeSavedPost(
        postId: postId,
        collectionId: id,
      );
    }
    if (_disposed) {
      return null;
    }
    _mutating = false;
    switch (result) {
      case Success<SaveState>():
        final List<SocialPostSummary> remaining = _state.items
            .where((SocialPostSummary item) => item.postId != postId)
            .toList();
        _collection = _collection.copyWith(
          itemCount: _collection.itemCount > 0 ? _collection.itemCount - 1 : 0,
        );
        _state = _state.copyWith(
          items: remaining,
          phase: remaining.isEmpty && !_state.hasMore
              ? ListPhase.empty
              : ListPhase.ready,
        );
        notifyListeners();
        return null;
      case Failure<SaveState>(:final failure):
        notifyListeners();
        return failure;
    }
  }

  Future<Result<CollectionSummary>> rename(String rawName) async {
    if (_disposed || _mutating || _collection.isDefault) {
      return Result<CollectionSummary>.failed(
        AppFailure(FailureKind.forbidden, apiCode: 'FORBIDDEN'),
      );
    }
    final String trimmed = rawName.trim();
    if (trimmed.isEmpty) {
      return Result<CollectionSummary>.failed(
        AppFailure(
          FailureKind.validation,
          apiCode: 'VALIDATION_FAILED',
          fieldErrors: const <String, String>{'name': 'REQUIRED'},
        ),
      );
    }
    _mutating = true;
    notifyListeners();

    final Result<CollectionSummary> result = await _repository.renameCollection(
      collectionId: _collection.id,
      name: trimmed,
    );
    if (_disposed) {
      return result;
    }
    _mutating = false;
    if (result case Success<CollectionSummary>(:final value)) {
      _collection = value;
    }
    notifyListeners();
    return result;
  }

  Future<Result<bool>> deleteCollection() async {
    if (_disposed || _mutating || _collection.isDefault) {
      return Result<bool>.failed(
        AppFailure(FailureKind.forbidden, apiCode: 'FORBIDDEN'),
      );
    }
    _mutating = true;
    notifyListeners();

    final Result<bool> result = await _repository.deleteCollection(
      collectionId: _collection.id,
    );
    if (!_disposed) {
      _mutating = false;
      notifyListeners();
    }
    return result;
  }

  @override
  void dispose() {
    _disposed = true;
    _state = _state.copyWith(generation: _state.generation + 1);
    super.dispose();
  }
}

/// MH-13: Chi tiết bộ sưu tập (bài trong bộ, bỏ lưu, đổi tên, xoá).
/// Bộ mặc định (`isDefault == true`) không hiển thị nút đổi tên hoặc xoá.
final class CollectionDetailScreen extends StatefulWidget {
  const CollectionDetailScreen({
    required this.controller,
    this.onOpenPost,
    this.onRenamed,
    this.onDeleted,
    this.onAuthRequired,
    this.autoLoad = true,
    super.key,
  });

  /// Route khớp sẵn trong `app_router.dart` để FE 4.1 thay PlaceholderScreen (Giả thuyết).
  static const String routeName = '/collections/:id';

  final CollectionDetailController controller;
  final ValueChanged<SocialPostSummary>? onOpenPost;
  final ValueChanged<CollectionSummary>? onRenamed;
  final VoidCallback? onDeleted;
  final VoidCallback? onAuthRequired;
  final bool autoLoad;

  @override
  State<CollectionDetailScreen> createState() => _CollectionDetailScreenState();
}

final class _CollectionDetailScreenState extends State<CollectionDetailScreen> {
  @override
  void initState() {
    super.initState();
    _scheduleLoadIfIdle();
  }

  @override
  void didUpdateWidget(covariant CollectionDetailScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.controller != widget.controller) {
      _scheduleLoadIfIdle();
    }
  }

  void _scheduleLoadIfIdle() {
    if (widget.autoLoad && widget.controller.state.phase == ListPhase.idle) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          unawaited(widget.controller.load());
        }
      });
    }
  }

  Future<void> _showRenameDialog() async {
    final CollectionSummary? renamed = await showDialog<CollectionSummary>(
      context: context,
      builder: (BuildContext dialogContext) =>
          _RenameCollectionDialog(controller: widget.controller),
    );
    if (renamed != null && mounted) {
      widget.onRenamed?.call(renamed);
    }
  }

  Future<void> _confirmDelete() async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: const Text('Xoá bộ sưu tập'),
        content: const Text(
          'Xoá bộ sưu tập này? Bài viết gốc vẫn được giữ nguyên.',
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Hủy'),
          ),
          FilledButton(
            key: const Key('confirm_delete_collection_button'),
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Xoá'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) {
      return;
    }
    final Result<bool> result = await widget.controller.deleteCollection();
    if (!mounted) {
      return;
    }
    switch (result) {
      case Success<bool>():
        widget.onDeleted?.call();
      case Failure<bool>(:final failure):
        final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(
          context,
        );
        messenger?.hideCurrentSnackBar();
        messenger?.showSnackBar(
          SnackBar(
            content: Text(
              failure.kind == FailureKind.serviceUnavailable
                  ? ServiceUnavailableBanner.defaultMessage
                  : SocialErrorMessages.forCollectionMutation(
                      failure,
                      isDeleteDefault: widget.controller.collection.isDefault,
                    ),
            ),
            backgroundColor: AppTokens.error,
          ),
        );
    }
  }

  Future<void> _handleRemovePost(SocialPostSummary post) async {
    final AppFailure? failure = await widget.controller.removePost(post.postId);
    if (!mounted) {
      return;
    }
    final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(
      context,
    );
    messenger?.hideCurrentSnackBar();
    if (failure != null) {
      messenger?.showSnackBar(
        SnackBar(
          content: Text(
            failure.kind == FailureKind.serviceUnavailable
                ? ServiceUnavailableBanner.defaultMessage
                : SocialErrorMessages.forSave(failure),
          ),
          backgroundColor: AppTokens.error,
        ),
      );
      return;
    }
    messenger?.showSnackBar(
      const SnackBar(content: Text('Đã bỏ lưu bài viết khỏi bộ sưu tập.')),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.controller,
    builder: (BuildContext context, Widget? child) {
      final CollectionSummary collection = widget.controller.collection;
      final ListState<SocialPostSummary> state = widget.controller.state;

      return Scaffold(
        appBar: BrandHeader.forScreen(
          context,
          title: collection.name,
          actions: <Widget>[
            if (!collection.isDefault) ...<Widget>[
              IconButton(
                key: const Key('rename_collection_button'),
                tooltip: 'Đổi tên bộ sưu tập',
                onPressed: widget.controller.isMutating
                    ? null
                    : _showRenameDialog,
                icon: const Icon(Icons.edit_outlined),
              ),
              IconButton(
                key: const Key('delete_collection_button'),
                tooltip: 'Xoá bộ sưu tập',
                onPressed: widget.controller.isMutating ? null : _confirmDelete,
                icon: const Icon(Icons.delete_outline),
              ),
            ],
          ],
        ),
        body: Align(
          alignment: Alignment.topCenter,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 840),
            child: _buildBody(context, state),
          ),
        ),
      );
    },
  );

  Widget _buildBody(BuildContext context, ListState<SocialPostSummary> state) {
    final AppFailure? failure = state.failure;
    switch (state.phase) {
      case ListPhase.idle:
      case ListPhase.loading:
        return const AsyncFeedback(phase: FeedbackPhase.loading);
      case ListPhase.empty:
        return const Center(
          child: Padding(
            padding: EdgeInsets.all(AppTokens.space24),
            child: Text('Chưa có bài viết nào trong bộ sưu tập này.'),
          ),
        );
      case ListPhase.error:
        if (failure?.kind == FailureKind.unauthenticated) {
          return Center(
            child: Padding(
              padding: const EdgeInsets.all(AppTokens.space24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  Text(SocialErrorMessages.forListLoad(failure!)),
                  const SizedBox(height: AppTokens.space12),
                  FilledButton(
                    onPressed: widget.onAuthRequired,
                    child: const Text('Đăng nhập'),
                  ),
                ],
              ),
            ),
          );
        }
        if (failure?.kind == FailureKind.serviceUnavailable) {
          return Center(
            child: Padding(
              padding: const EdgeInsets.all(AppTokens.space16),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 480),
                child: ServiceUnavailableBanner(
                  onRetry: widget.controller.load,
                ),
              ),
            ),
          );
        }
        return AsyncFeedback(
          phase: FeedbackPhase.error,
          onRetry: widget.controller.load,
        );
      case ListPhase.ready:
      case ListPhase.loadingMore:
        return ListView.separated(
          key: PageStorageKey(widget.controller.collection.id),
          padding: const EdgeInsets.all(AppTokens.space16),
          itemCount: state.items.length + (state.hasMore ? 1 : 0),
          separatorBuilder: (BuildContext context, int index) =>
              const SizedBox(height: AppTokens.space8),
          itemBuilder: (BuildContext context, int index) {
            if (index >= state.items.length) {
              return Center(
                child: state.phase == ListPhase.loadingMore
                    ? const Padding(
                        padding: EdgeInsets.all(AppTokens.space12),
                        child: CircularProgressIndicator(),
                      )
                    : OutlinedButton(
                        onPressed: widget.controller.loadMore,
                        child: Text(
                          state.failure == null ? 'Tải thêm' : 'Thử lại',
                        ),
                      ),
              );
            }
            final SocialPostSummary post = state.items[index];
            return Material(
              color: AppTokens.surface,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                side: const BorderSide(color: AppTokens.border),
              ),
              clipBehavior: Clip.antiAlias,
              child: ListTile(
                key: Key('collection_item_${post.postId}'),
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: AppTokens.space16,
                  vertical: AppTokens.space8,
                ),
                leading: Container(
                  width: 40,
                  height: 40,
                  decoration: BoxDecoration(
                    color: AppTokens.canvasWarm,
                    borderRadius: BorderRadius.circular(AppTokens.innerRadius),
                  ),
                  child: const Icon(
                    Icons.bookmark_border_rounded,
                    size: 20,
                    color: AppTokens.ink,
                  ),
                ),
                title: Text(
                  post.captionExcerpt ?? 'Bài viết #${post.postId}',
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    color: AppTokens.ink,
                  ),
                ),
                subtitle: Text(
                  '${post.authorDisplayName ?? 'Người dùng'} · ${post.likeCount} lượt thích',
                  style: const TextStyle(
                    fontSize: AppTokens.label,
                    color: AppTokens.muted,
                  ),
                ),
                trailing: IconButton(
                  key: Key('remove_saved_post_${post.postId}'),
                  tooltip: 'Bỏ lưu',
                  onPressed:
                      widget.controller.isMutating ||
                          state.phase == ListPhase.loadingMore
                      ? null
                      : () => _handleRemovePost(post),
                  icon: const Icon(Icons.bookmark_remove_outlined),
                ),
                onTap: () => widget.onOpenPost?.call(post),
              ),
            );
          },
        );
    }
  }
}

final class _RenameCollectionDialog extends StatefulWidget {
  const _RenameCollectionDialog({required this.controller});

  final CollectionDetailController controller;

  @override
  State<_RenameCollectionDialog> createState() =>
      _RenameCollectionDialogState();
}

final class _RenameCollectionDialogState
    extends State<_RenameCollectionDialog> {
  late final TextEditingController _nameController = TextEditingController(
    text: widget.controller.collection.name,
  );
  String? _errorText;
  bool _submitting = false;

  @override
  void dispose() {
    _nameController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    setState(() {
      _submitting = true;
      _errorText = null;
    });
    final Result<CollectionSummary> result = await widget.controller.rename(
      _nameController.text,
    );
    if (!mounted) {
      return;
    }
    switch (result) {
      case Success<CollectionSummary>(:final value):
        Navigator.of(context).pop(value);
      case Failure<CollectionSummary>(:final failure):
        setState(() {
          _submitting = false;
          _errorText = failure.kind == FailureKind.serviceUnavailable
              ? ServiceUnavailableBanner.defaultMessage
              : SocialErrorMessages.forCollectionMutation(failure);
        });
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Đổi tên bộ sưu tập'),
    content: TextField(
      autocorrect: false,
      enableSuggestions: false,
      key: const Key('rename_collection_name_field'),
      controller: _nameController,
      autofocus: true,
      enabled: !_submitting,
      decoration: InputDecoration(labelText: 'Tên mới', errorText: _errorText),
    ),
    actions: <Widget>[
      TextButton(
        onPressed: _submitting ? null : () => Navigator.of(context).pop(),
        child: const Text('Hủy'),
      ),
      FilledButton(
        key: const Key('confirm_rename_collection_button'),
        onPressed: _submitting ? null : _submit,
        child: const Text('Lưu'),
      ),
    ],
  );
}

import 'dart:async';

import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart' as core;
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/async_feedback.dart';
import 'social_models.dart';
import 'social_repository.dart';

/// Controller trạng thái lưu bài lạc quan (WP43-S9.2, FE-SQ07).
final class SaveController extends ChangeNotifier {
  SaveController({
    required this._repository,
    required this.postId,
    required bool initialSaved,
    String? initialCollectionId,
  }) : _saved = initialSaved,
       _collectionId = initialCollectionId;

  final SocialRepository _repository;
  final String postId;

  bool _saved;
  String? _collectionId;
  bool _isSubmitting = false;
  AppFailure? _lastFailure;
  bool _disposed = false;

  SocialRepository get repository => _repository;
  bool get saved => _saved;
  String? get collectionId => _collectionId;
  bool get isSubmitting => _isSubmitting;
  AppFailure? get lastFailure => _lastFailure;

  Future<AppFailure?> saveToCollection({String? collectionId}) async {
    if (_isSubmitting || _disposed) {
      return null;
    }

    final bool prevSaved = _saved;
    final String? prevCollectionId = _collectionId;

    _isSubmitting = true;
    _lastFailure = null;
    _saved = true;
    if (collectionId != null) {
      _collectionId = collectionId;
    }
    notifyListeners();

    final Result<SaveState> result = await _repository.savePost(
      postId: postId,
      collectionId: collectionId,
    );
    if (_disposed) {
      return null;
    }
    switch (result) {
      case Success<SaveState>(:final value):
        _saved = value.saved;
        _collectionId = value.collectionId;
        _lastFailure = null;
        _isSubmitting = false;
        notifyListeners();
        return null;
      case Failure<SaveState>(:final failure):
        _saved = prevSaved;
        _collectionId = prevCollectionId;
        _lastFailure = failure;
        _isSubmitting = false;
        notifyListeners();
        return failure;
    }
  }

  Future<AppFailure?> removeSaved({String? collectionId}) async {
    if (_isSubmitting || _disposed) {
      return null;
    }

    final bool prevSaved = _saved;
    final String? prevCollectionId = _collectionId;

    _isSubmitting = true;
    _lastFailure = null;
    _saved = false;
    notifyListeners();

    final Result<SaveState> result = await _repository.removeSavedPost(
      postId: postId,
      collectionId: collectionId,
    );
    if (_disposed) {
      return null;
    }
    switch (result) {
      case Success<SaveState>(:final value):
        _saved = value.saved;
        _collectionId = value.collectionId;
        _lastFailure = null;
        _isSubmitting = false;
        notifyListeners();
        return null;
      case Failure<SaveState>(:final failure):
        _saved = prevSaved;
        _collectionId = prevCollectionId;
        _lastFailure = failure;
        _isSubmitting = false;
        notifyListeners();
        return failure;
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}

/// Nút Lưu trên thẻ bài / chi tiết bài, mở sheet chọn bộ sưu tập (FE-SQ07).
final class SaveButton extends StatelessWidget {
  const SaveButton({
    required this.controller,
    this.onAuthRequired,
    this.onViewCollection,
    super.key,
  });

  final SaveController controller;
  final VoidCallback? onAuthRequired;
  final ValueChanged<String>? onViewCollection;

  Future<void> _openPicker(BuildContext context) async {
    final _SheetChoice? choice = await showModalBottomSheet<_SheetChoice>(
      context: context,
      builder: (BuildContext sheetContext) => _CollectionPickerSheet(
        repository: controller.repository,
        isCurrentlySaved: controller.saved,
        onAuthRequired: onAuthRequired,
      ),
    );
    if (choice == null || !context.mounted) {
      return;
    }
    final AppFailure? failure = choice.removeFromDefault
        ? await controller.removeSaved()
        : await controller.saveToCollection(collectionId: choice.collectionId);
    if (!context.mounted) {
      return;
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
          content: Text(SocialErrorMessages.forSave(failure)),
          backgroundColor: AppTokens.error,
        ),
      );
      return;
    }
    if (choice.removeFromDefault) {
      messenger?.showSnackBar(
        const SnackBar(content: Text('Đã bỏ lưu khỏi mục Đã lưu.')),
      );
      return;
    }
    final String? savedId = controller.collectionId;
    messenger?.showSnackBar(
      SnackBar(
        content: const Text('Đã lưu bài viết.'),
        action: savedId != null && onViewCollection != null
            ? SnackBarAction(
                label: 'Xem bộ sưu tập',
                onPressed: () => onViewCollection!(savedId),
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
      return Semantics(
        button: true,
        label: isSaved ? 'Đã lưu bài viết' : 'Lưu bài viết',
        child: InkWell(
          key: const Key('save_button'),
          borderRadius: BorderRadius.circular(AppTokens.chipRadius),
          onTap: busy ? null : () => _openPicker(context),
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
              child: Icon(
                isSaved ? Icons.bookmark : Icons.bookmark_border,
                color: isSaved ? AppTokens.brand : AppTokens.muted,
                size: 22,
              ),
            ),
          ),
        ),
      );
    },
  );
}

final class _SheetChoice {
  const _SheetChoice.save(this.collectionId) : removeFromDefault = false;
  const _SheetChoice.removeDefault()
    : collectionId = null,
      removeFromDefault = true;

  final String? collectionId;
  final bool removeFromDefault;
}

final class _CollectionPickerSheet extends StatefulWidget {
  const _CollectionPickerSheet({
    required this.repository,
    required this.isCurrentlySaved,
    this.onAuthRequired,
  });

  final SocialRepository repository;
  final bool isCurrentlySaved;
  final VoidCallback? onAuthRequired;

  @override
  State<_CollectionPickerSheet> createState() => _CollectionPickerSheetState();
}

final class _CollectionPickerSheetState extends State<_CollectionPickerSheet> {
  bool _loading = true;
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
    final Result<core.Page<CollectionSummary>> result = await widget.repository
        .myCollections(page: PageRequest.first(50));
    if (!mounted) {
      return;
    }
    switch (result) {
      case Success<core.Page<CollectionSummary>>(:final value):
        setState(() {
          _collections = value.items;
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
            Text(
              'Lưu vào bộ sưu tập',
              style: Theme.of(context).textTheme.titleMedium,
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
                        title: Text(col.name),
                        subtitle: Text('${col.itemCount} bài viết'),
                        onTap: () => Navigator.of(
                          context,
                        ).pop(_SheetChoice.save(col.isDefault ? null : col.id)),
                      );
                    },
                  ),
                ),
              if (widget.isCurrentlySaved)
                TextButton.icon(
                  onPressed: () =>
                      Navigator.of(context)
                          .pop(const _SheetChoice.removeDefault()),
                  icon: const Icon(Icons.bookmark_remove_outlined),
                  label: const Text('Bỏ lưu khỏi Đã lưu'),
                ),
            ],
          ],
        ),
      ),
    );
  }
}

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
import 'social_models.dart';
import 'social_repository.dart';

/// Controller quản lý danh sách bộ sưu tập cho MH-12 (WP43-S9.2, TC-FE-1302).
final class CollectionListController extends ChangeNotifier {
  CollectionListController(this._repository);

  final SocialRepository _repository;
  ListState<CollectionSummary> _state = ListState<CollectionSummary>();
  bool _creating = false;
  bool _disposed = false;

  ListState<CollectionSummary> get state => _state;
  bool get isCreating => _creating;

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

    final Result<core.Page<CollectionSummary>> result = await _repository
        .myCollections(page: PageRequest.first(20));
    if (_disposed || _state.generation != generation) {
      return;
    }
    _state = switch (result) {
      Success<core.Page<CollectionSummary>>(:final value) => _state.copyWith(
        items: value.items,
        nextCursor: value.nextCursor,
        hasMore: value.hasMore,
        clearCursor: !value.hasMore,
        phase: value.items.isEmpty ? ListPhase.empty : ListPhase.ready,
        clearFailure: true,
      ),
      Failure<core.Page<CollectionSummary>>(:final failure) => _state.copyWith(
        phase: ListPhase.error,
        failure: failure,
      ),
    };
    notifyListeners();
  }

  Future<void> loadMore() async {
    final String? cursor = _state.nextCursor;
    if (_creating ||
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

    final Result<core.Page<CollectionSummary>> result = await _repository
        .myCollections(page: PageRequest.next(cursor, 20));
    if (_disposed || _state.generation != generation) {
      return;
    }
    _state = switch (result) {
      Success<core.Page<CollectionSummary>>(:final value) => _state.copyWith(
        items: {
          for (final item in [..._state.items, ...value.items]) item.id: item,
        }.values.toList(),
        nextCursor: value.nextCursor,
        hasMore: value.hasMore,
        clearCursor: !value.hasMore,
        phase: ListPhase.ready,
        clearFailure: true,
      ),
      Failure<core.Page<CollectionSummary>>(:final failure) => _state.copyWith(
        phase: ListPhase.ready,
        failure: failure,
      ),
    };
    notifyListeners();
  }

  /// Tạo bộ mới và cập nhật ngay danh sách hiện tại mà không cần tải lại app.
  Future<Result<CollectionSummary>> createCollection(String rawName) async {
    if (_disposed ||
        _creating ||
        _state.phase == ListPhase.loadingMore ||
        _state.phase == ListPhase.loading) {
      return Result.failed(AppFailure(FailureKind.conflict));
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
    _creating = true;
    notifyListeners();

    final Result<CollectionSummary> result = await _repository.createCollection(
      name: trimmed,
    );
    if (_disposed) {
      return result;
    }
    _creating = false;
    if (result case Success<CollectionSummary>(:final value)) {
      final List<CollectionSummary> updated = <CollectionSummary>[
        ..._state.items,
        value,
      ];
      _state = _state.copyWith(
        items: updated,
        phase: ListPhase.ready,
        clearFailure: true,
      );
    }
    notifyListeners();
    return result;
  }

  void applyRenamed(CollectionSummary updated) {
    final List<CollectionSummary> next = _state.items
        .map((CollectionSummary item) => item.id == updated.id ? updated : item)
        .toList();
    _state = _state.copyWith(items: next);
    notifyListeners();
  }

  void applyDeleted(String collectionId) {
    final List<CollectionSummary> next = _state.items
        .where((CollectionSummary item) => item.id != collectionId)
        .toList();
    _state = _state.copyWith(
      items: next,
      phase: next.isEmpty ? ListPhase.empty : ListPhase.ready,
    );
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _state = _state.copyWith(generation: _state.generation + 1);
    super.dispose();
  }
}

/// MH-12: Danh sách bộ sưu tập và nút tạo bộ mới (WP43-S9.2, TC-FE-1302).
final class CollectionListScreen extends StatefulWidget {
  const CollectionListScreen({
    required this.controller,
    this.onOpenCollection,
    this.onAuthRequired,
    this.autoLoad = true,
    super.key,
  });

  /// Route đề xuất để FE 4.1 đăng ký trong `app_router.dart` (Giả thuyết).
  static const String routeName = '/collections';

  final CollectionListController controller;
  final ValueChanged<CollectionSummary>? onOpenCollection;
  final VoidCallback? onAuthRequired;
  final bool autoLoad;

  @override
  State<CollectionListScreen> createState() => _CollectionListScreenState();
}

final class _CollectionListScreenState extends State<CollectionListScreen> {
  @override
  void initState() {
    super.initState();
    _scheduleLoadIfIdle();
  }

  @override
  void didUpdateWidget(covariant CollectionListScreen oldWidget) {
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

  Future<void> _showCreateDialog() async {
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) => _CreateCollectionDialog(
        controller: widget.controller,
        onAuthRequired: widget.onAuthRequired,
      ),
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.controller,
    builder: (BuildContext context, Widget? child) {
      final ListState<CollectionSummary> state = widget.controller.state;
      final AppFailure? failure = state.failure;

      return Scaffold(
        appBar: BrandHeader.forScreen(
          context,
          title: 'Bộ sưu tập',
          actions: <Widget>[
            if (state.phase != ListPhase.empty)
              TextButton.icon(
                key: const Key('create_collection_button'),
                onPressed:
                    widget.controller.isCreating ||
                        state.phase == ListPhase.loadingMore ||
                        state.phase == ListPhase.loading
                    ? null
                    : _showCreateDialog,
                icon: const Icon(Icons.add),
                label: const Text('Tạo bộ sưu tập'),
              ),
          ],
        ),
        body: Align(
          alignment: Alignment.topCenter,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 840),
            child: _buildBody(context, state, failure),
          ),
        ),
      );
    },
  );

  Widget _buildBody(
    BuildContext context,
    ListState<CollectionSummary> state,
    AppFailure? failure,
  ) {
    switch (state.phase) {
      case ListPhase.idle:
      case ListPhase.loading:
        return const AsyncFeedback(phase: FeedbackPhase.loading);
      case ListPhase.empty:
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(AppTokens.space24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                const Text(
                  'Chưa có bộ sưu tập nào. Bộ “Đã lưu” được tạo khi bạn lưu bài lần đầu.',
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: AppTokens.space12),
                FilledButton.icon(
                  key: const Key('create_collection_button'),
                  onPressed: _showCreateDialog,
                  icon: const Icon(Icons.add),
                  label: const Text('Tạo bộ sưu tập'),
                ),
              ],
            ),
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
                  Text(
                    SocialErrorMessages.forListLoad(failure!),
                    textAlign: TextAlign.center,
                  ),
                  const SizedBox(height: AppTokens.space12),
                  FilledButton(
                    key: const Key('collections_login_button'),
                    onPressed: widget.onAuthRequired,
                    child: const Text('Đăng nhập'),
                  ),
                ],
              ),
            ),
          );
        }
        if (failure?.kind == FailureKind.serviceUnavailable &&
            failure?.apiCode == 'INTEGRATION_UNAVAILABLE') {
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
          key: const PageStorageKey('collections'),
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
            final CollectionSummary collection = state.items[index];
            return Material(
              color: AppTokens.surface,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                side: const BorderSide(color: AppTokens.border),
              ),
              clipBehavior: Clip.antiAlias,
              child: ListTile(
                key: Key('collection_tile_${collection.id}'),
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: AppTokens.space16,
                  vertical: AppTokens.space8,
                ),
                leading: Container(
                  width: 40,
                  height: 40,
                  decoration: BoxDecoration(
                    color: collection.isDefault
                        ? AppTokens.brandSoft
                        : AppTokens.canvasWarm,
                    borderRadius: BorderRadius.circular(AppTokens.innerRadius),
                  ),
                  child: Icon(
                    collection.isDefault
                        ? Icons.bookmark_rounded
                        : Icons.collections_bookmark_outlined,
                    color: collection.isDefault
                        ? AppTokens.brand
                        : AppTokens.ink,
                    size: 20,
                  ),
                ),
                title: Text(
                  collection.name,
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    color: AppTokens.ink,
                  ),
                ),
                subtitle: Text(
                  collection.isDefault
                      ? 'Mặc định · ${collection.itemCount} bài viết'
                      : '${collection.itemCount} bài viết',
                  style: const TextStyle(
                    fontSize: AppTokens.label,
                    color: AppTokens.muted,
                  ),
                ),
                trailing: const Icon(
                  Icons.chevron_right_rounded,
                  color: AppTokens.muted,
                ),
                onTap: () => widget.onOpenCollection?.call(collection),
              ),
            );
          },
        );
    }
  }
}

final class _CreateCollectionDialog extends StatefulWidget {
  const _CreateCollectionDialog({
    required this.controller,
    this.onAuthRequired,
  });

  final CollectionListController controller;
  final VoidCallback? onAuthRequired;

  @override
  State<_CreateCollectionDialog> createState() =>
      _CreateCollectionDialogState();
}

final class _CreateCollectionDialogState
    extends State<_CreateCollectionDialog> {
  final TextEditingController _nameController = TextEditingController();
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
    final Result<CollectionSummary> result = await widget.controller
        .createCollection(_nameController.text);
    if (!mounted) {
      return;
    }
    switch (result) {
      case Success<CollectionSummary>():
        Navigator.of(context).pop();
      case Failure<CollectionSummary>(:final failure):
        if (failure.kind == FailureKind.unauthenticated &&
            widget.onAuthRequired != null) {
          Navigator.of(context).pop();
          widget.onAuthRequired!();
          return;
        }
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
    title: const Text('Tạo bộ sưu tập'),
    content: TextField(
      autocorrect: false,
      enableSuggestions: false,
      key: const Key('create_collection_name_field'),
      controller: _nameController,
      autofocus: true,
      enabled: !_submitting,
      decoration: InputDecoration(
        labelText: 'Tên bộ sưu tập',
        hintText: 'Ví dụ: Quán ăn đêm',
        errorText: _errorText,
      ),
    ),
    actions: <Widget>[
      TextButton(
        onPressed: _submitting ? null : () => Navigator.of(context).pop(),
        child: const Text('Hủy'),
      ),
      FilledButton(
        key: const Key('confirm_create_collection_button'),
        onPressed: _submitting ? null : _submit,
        child: const Text('Tạo'),
      ),
    ],
  );
}

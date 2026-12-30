import 'dart:async';

import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../shared/widgets/brand_header.dart';

import '../../core/theme/app_tokens.dart';
import '../../core/failure/app_failure.dart';
import '../../core/transport/graphql_transport.dart';

enum NotificationTarget { post, profile }

typedef OpenNotification = Future<bool> Function(
  NotificationTarget target,
  String id,
);
typedef Notice = ({
  String id,
  String title,
  String time,
  bool read,
  NotificationTarget target,
  String targetId,
});
typedef NoticePage = ({List<Notice> items, String? next});

/// UI boundary only. The deployed graph currently exposes the count alone.
abstract interface class NotificationInbox {
  Future<NoticePage> page(String? after);
  Future<int> markRead(String id);
  Future<int> markAllRead();
}

class NotificationController extends ChangeNotifier {
  NotificationController(this.api, {this.inbox});
  final GraphQLTransport api;
  final NotificationInbox? inbox;
  int? unread;
  List<Notice> items = [];
  String? next, error;
  bool busy = false;
  bool _disposed = false;
  final _seenCursors = <String>{};

  void _clearHistory() {
    _seenCursors.clear();
    items = [];
    next = null;
  }

  Future<void> _run(Future<void> Function() work) async {
    if (busy || _disposed) return;
    busy = true;
    error = null;
    notifyListeners();
    try {
      await work();
    } catch (_) {
      if (!_disposed) error = 'Chưa cập nhật được thông báo. Vui lòng thử lại.';
    } finally {
      busy = false;
      if (!_disposed) notifyListeners();
    }
  }

  Future<void> load({bool more = false}) => _run(() async {
    final source = inbox;
    if (!more) {
      final response = await api.query(
        'query Unread {unreadNotificationCount}',
        auth: AuthMode.required,
      );
      if (_disposed) return;
      if (!response.isSuccess &&
          AppFailure.fromTransport(response).kind ==
              FailureKind.unauthenticated) {
        unread = null;
        _clearHistory();
        error = 'Phiên đã hết. Vui lòng đăng nhập lại.';
        return;
      }
      final count = response.data?['unreadNotificationCount'];
      if (!response.isSuccess || count is! int || count < 0) {
        throw const FormatException();
      }
      unread = count;
    }
    if (source == null || more && next == null) return;
    final page = await source.page(more ? next : null);
    if (_disposed) return;
    if (!more) _seenCursors.clear();
    items = {
      for (final item in [if (more) ...items, ...page.items]) item.id: item,
    }.values.toList();
    final cursor = page.next;
    next =
        page.items.isNotEmpty &&
            cursor != null &&
            cursor.isNotEmpty &&
            _seenCursors.add(cursor)
        ? cursor
        : null;
  });

  Future<void> mark([String? id]) => _run(() async {
    final source = inbox;
    if (source == null) return;
    final count = id == null
        ? await source.markAllRead()
        : await source.markRead(id);
    if (_disposed) return;
    if (count < 0) throw const FormatException();
    unread = count;
    items = [
      for (final n in items)
        if (id == null || id == n.id)
          (
            id: n.id,
            title: n.title,
            time: n.time,
            read: true,
            target: n.target,
            targetId: n.targetId,
          )
        else
          n,
    ];
  });
  @override
  void dispose() {
    _disposed = true;
    _clearHistory();
    super.dispose();
  }
}

class NotificationBell extends StatelessWidget {
  const NotificationBell({
    super.key,
    required this.controller,
    required this.onOpen,
  });
  final NotificationController controller;
  final VoidCallback onOpen;
  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (context, child) {
      final count = controller.unread;
      return IconButton(
        tooltip: 'Thông báo',
        onPressed: onOpen,
        icon: Badge(
          isLabelVisible: count != null && count > 0,
          label: Text(count.toString()),
          child: const Icon(Icons.notifications_outlined),
        ),
      );
    },
  );
}

class NotificationDropdown extends StatefulWidget {
  const NotificationDropdown({
    super.key,
    required this.api,
    required this.onViewAll,
  });

  final GraphQLTransport api;
  final VoidCallback onViewAll;

  @override
  State<NotificationDropdown> createState() => _NotificationDropdownState();
}

class _NotificationDropdownState extends State<NotificationDropdown> {
  late final _model = NotificationController(widget.api);
  final _menu = MenuController();
  bool _unreadOnly = false;

  @override
  void dispose() {
    _model.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MenuAnchor(
    controller: _menu,
    useRootOverlay: true,
    alignmentOffset: const Offset(0, 6),
    style: MenuStyle(
      alignment: AlignmentDirectional.bottomEnd,
      backgroundColor: const WidgetStatePropertyAll(AppTokens.surface),
      padding: const WidgetStatePropertyAll(EdgeInsets.zero),
      shape: WidgetStatePropertyAll(
        RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppTokens.panelRadius),
          side: const BorderSide(color: AppTokens.border),
        ),
      ),
    ),
    onOpen: () {
      setState(() => _unreadOnly = false);
      unawaited(_model.load());
    },
    builder: (context, menu, child) => NotificationBell(
      controller: _model,
      onOpen: () => menu.isOpen ? menu.close() : menu.open(),
    ),
    menuChildren: [
      Builder(
        builder: (context) => SizedBox(
          width: math.min(360, MediaQuery.sizeOf(context).width - 24),
          child: Padding(
            padding: const EdgeInsets.all(AppTokens.space16),
            child: ListenableBuilder(
              listenable: _model,
              builder: (context, _) => Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    'Thông báo',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: AppTokens.space8),
                  Wrap(
                    spacing: AppTokens.space8,
                    children: [
                      ChoiceChip(
                        label: const Text('Tất cả'),
                        selected: !_unreadOnly,
                        onSelected: (_) => setState(() => _unreadOnly = false),
                      ),
                      ChoiceChip(
                        label: const Text('Chưa đọc'),
                        selected: _unreadOnly,
                        onSelected: (_) => setState(() => _unreadOnly = true),
                      ),
                    ],
                  ),
                  const Divider(height: AppTokens.space24),
                  if (_model.busy)
                    const LinearProgressIndicator()
                  else if (_model.error case final message?)
                    Text(message)
                  else if (_model.unread case final count?)
                    Text(
                      count == 0
                          ? 'Bạn không có thông báo chưa đọc.'
                          : '$count thông báo chưa đọc.',
                    ),
                  if (!_model.busy &&
                      _model.error == null &&
                      (!_unreadOnly || (_model.unread ?? 0) > 0)) ...[
                    const SizedBox(height: AppTokens.space8),
                    const Text(
                      'Danh sách chi tiết chưa khả dụng.',
                      style: TextStyle(color: AppTokens.muted),
                    ),
                  ],
                  const SizedBox(height: AppTokens.space8),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton(
                      onPressed: () {
                        _menu.close();
                        widget.onViewAll();
                      },
                      child: const Text('Xem tất cả'),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    ],
  );
}

class NotificationScreen extends StatefulWidget {
  const NotificationScreen({
    super.key,
    required this.api,
    this.controller,
    this.onOpen,
  });
  final GraphQLTransport api;
  final NotificationController? controller;
  final OpenNotification? onOpen;
  @override
  State<NotificationScreen> createState() => _NotificationScreenState();
}

class _NotificationScreenState extends State<NotificationScreen> {
  late NotificationController model;
  bool _opening = false;

  void _bind() {
    _opening = false;
    final current = model =
        widget.controller ?? NotificationController(widget.api);
    // The shared bell may already be mounted when the inbox is built.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && identical(model, current)) unawaited(current.load());
    });
  }

  @override
  void initState() {
    super.initState();
    _bind();
  }

  @override
  void didUpdateWidget(NotificationScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.controller == widget.controller &&
        (widget.controller != null || oldWidget.api == widget.api)) {
      return;
    }
    if (oldWidget.controller == null) model.dispose();
    _bind();
  }

  @override
  void dispose() {
    if (widget.controller == null) model.dispose();
    super.dispose();
  }

  Future<void> _open(Notice n) async {
    final open = widget.onOpen;
    if (_opening || open == null) return;
    final current = model;
    _opening = true;
    String? message;
    try {
      if (n.targetId.trim().isEmpty || !await open(n.target, n.targetId)) {
        message = 'Nội dung không còn khả dụng.';
      }
    } on Exception {
      message = 'Chưa mở được nội dung. Vui lòng thử lại.';
    } finally {
      if (identical(model, current)) _opening = false;
    }
    if (message != null && mounted && identical(model, current)) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: model,
    builder: (context, child) {
      final count = model.unread;
      return Scaffold(
        appBar: BrandHeader.forScreen(
          context,
          title: 'Thông báo',
          actions: [
            IconButton(
              onPressed: model.busy ? null : () => model.load(),
              tooltip: 'Tải lại',
              icon: const Icon(Icons.refresh),
            ),
          ],
        ),
        body: LayoutBuilder(
          builder: (context, box) {
            final double side = math.max(16.0, (box.maxWidth - 748) / 2);
            return ListView(
              padding: EdgeInsets.symmetric(horizontal: side, vertical: 16),
              children: [
                if (model.busy) const LinearProgressIndicator(),
                if (model.error != null)
                  ListTile(
                    title: Text(
                      model.error!,
                      style: const TextStyle(color: AppTokens.error),
                    ),
                    trailing: TextButton(
                      onPressed: model.busy ? null : () => model.load(),
                      child: const Text('Thử lại'),
                    ),
                  ),
                if (count != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: AppTokens.space12),
                    child: Material(
                      color: AppTokens.surface,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(
                          AppTokens.panelRadius,
                        ),
                        side: const BorderSide(color: AppTokens.border),
                      ),
                      clipBehavior: Clip.antiAlias,
                      child: ListTile(
                        leading: Container(
                          width: 38,
                          height: 38,
                          decoration: BoxDecoration(
                            color: count > 0
                                ? AppTokens.brandSoft
                                : AppTokens.canvasWarm,
                            borderRadius: BorderRadius.circular(
                              AppTokens.innerRadius,
                            ),
                          ),
                          child: Icon(
                            Icons.notifications_outlined,
                            color: count > 0
                                ? AppTokens.brand
                                : AppTokens.muted,
                            size: 20,
                          ),
                        ),
                        title: Text(
                          count == 0
                              ? 'Bạn đã đọc hết thông báo.'
                              : 'Bạn có $count thông báo chưa đọc.',
                          style: const TextStyle(fontWeight: FontWeight.w600),
                        ),
                      ),
                    ),
                  ),
                if (model.inbox == null && count != null)
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: AppTokens.space4),
                    child: Text(
                      'Danh sách chi tiết chưa khả dụng.',
                      style: TextStyle(
                        fontSize: AppTokens.label,
                        color: AppTokens.muted,
                      ),
                    ),
                  ),
                if (model.inbox != null) ...[
                  if ((count ?? 0) > 0)
                    Align(
                      alignment: Alignment.centerRight,
                      child: TextButton(
                        onPressed: model.busy ? null : () => model.mark(),
                        child: const Text('Đánh dấu đã đọc tất cả'),
                      ),
                    ),
                  if (model.items.isEmpty && !model.busy && model.error == null)
                    const Text('Chưa có thông báo.'),
                  for (final item in model.items)
                    Padding(
                      padding: const EdgeInsets.only(bottom: AppTokens.space8),
                      child: Material(
                        color: item.read
                            ? AppTokens.surface
                            : const Color(0xFFFDF5F2),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(
                            AppTokens.panelRadius,
                          ),
                          side: BorderSide(
                            color: item.read
                                ? AppTokens.border
                                : AppTokens.brand.withValues(alpha: 0.3),
                          ),
                        ),
                        clipBehavior: Clip.antiAlias,
                        child: ListTile(
                          leading: Icon(
                            item.target == NotificationTarget.post
                                ? Icons.article_outlined
                                : Icons.person_outline_rounded,
                            color: item.read
                                ? AppTokens.muted
                                : AppTokens.brand,
                          ),
                          title: Text(
                            item.title,
                            style: TextStyle(
                              fontWeight: item.read
                                  ? FontWeight.w400
                                  : FontWeight.w600,
                              color: AppTokens.ink,
                            ),
                          ),
                          subtitle: Text(
                            item.time,
                            style: const TextStyle(
                              fontSize: AppTokens.label,
                              color: AppTokens.muted,
                            ),
                          ),
                          trailing: item.read
                              ? null
                              : IconButton(
                                  tooltip: 'Đánh dấu đã đọc',
                                  icon: const Icon(Icons.done_rounded),
                                  color: AppTokens.brand,
                                  onPressed: model.busy
                                      ? null
                                      : () => model.mark(item.id),
                                ),
                          onTap: widget.onOpen == null
                              ? null
                              : () => _open(item),
                        ),
                      ),
                    ),
                  if (model.next != null)
                    TextButton(
                      onPressed: model.busy
                          ? null
                          : () => model.load(more: true),
                      child: const Text('Tải thêm'),
                    ),
                ],
              ],
            );
          },
        ),
      );
    },
  );
}

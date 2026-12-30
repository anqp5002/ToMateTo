import 'dart:async';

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
        body: Align(
          alignment: Alignment.topCenter,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 780),
            child: ListView(
              padding: const EdgeInsets.all(16),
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
                  Card(
                    child: ListTile(
                      leading: const Icon(Icons.notifications_outlined),
                      title: Text(
                        count == 0
                            ? 'Bạn đã đọc hết thông báo.'
                            : 'Bạn có $count thông báo chưa đọc.',
                      ),
                      subtitle: model.inbox == null
                          ? const Text('Danh sách chi tiết chưa khả dụng.')
                          : null,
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
                    Card(
                      color: item.read
                          ? AppTokens.surface
                          : AppTokens.successBackground,
                      child: ListTile(
                        leading: Icon(
                          item.target == NotificationTarget.post
                              ? Icons.article_outlined
                              : Icons.person_outline,
                        ),
                        title: Text(
                          item.title,
                          style: TextStyle(
                            fontWeight: item.read
                                ? FontWeight.normal
                                : FontWeight.bold,
                          ),
                        ),
                        subtitle: Text(item.time),
                        trailing: item.read
                            ? null
                            : IconButton(
                                tooltip: 'Đánh dấu đã đọc',
                                icon: const Icon(Icons.done),
                                onPressed: model.busy
                                    ? null
                                    : () => model.mark(item.id),
                              ),
                        onTap: widget.onOpen == null ? null : () => _open(item),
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
            ),
          ),
        ),
      );
    },
  );
}

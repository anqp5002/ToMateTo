import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import 'assistant_controller.dart';
import 'assistant_repository.dart';

final class AssistantScreen extends StatefulWidget {
  const AssistantScreen({
    required this.controller,
    this.onLogin,
    this.startCreate,
    super.key,
  });
  final AssistantController controller;
  final VoidCallback? onLogin;
  final Future<void> Function(AssistantPostDraft draft)? startCreate;

  @override
  State<AssistantScreen> createState() => _AssistantScreenState();
}

final class _AssistantScreenState extends State<AssistantScreen> {
  final TextEditingController input = TextEditingController();
  bool openingDraft = false;

  Future<void> _useDraft(AssistantMessage message) async {
    final repository = widget.controller.repository;
    final startCreate = widget.startCreate;
    if (repository == null || startCreate == null || openingDraft) return;
    setState(() => openingDraft = true);
    try {
      final result = await repository.useDraft(message.id);
      if (!mounted) return;
      switch (result) {
        case Success<AssistantPostDraft>(:final value):
          await startCreate(value);
        case Failure<AssistantPostDraft>(:final failure):
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text(switch (failure.kind) {
                FailureKind.forbidden =>
                  'Bạn không có quyền sử dụng bản nháp này.',
                FailureKind.notFound => 'Bản nháp không còn khả dụng.',
                FailureKind.unauthenticated => 'Vui lòng đăng nhập lại.',
                _ => 'Chưa mở được bản nháp. Vui lòng thử lại.',
              }),
            ),
          );
      }
    } finally {
      if (mounted) setState(() => openingDraft = false);
    }
  }

  @override
  void initState() {
    super.initState();
    widget.controller.loadSessions();
  }

  @override
  void dispose() {
    input.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Trợ lý món ăn')),
    body: ListenableBuilder(
      listenable: widget.controller,
      builder: (context, _) {
        final c = widget.controller;
        return Column(
          children: [
            Expanded(
              child: ListView(
                padding: const EdgeInsets.all(AppTokens.space16),
                children: [
                  if (c.failure?.kind == FailureKind.unauthenticated) ...[
                    const Text('Đăng nhập để sử dụng trợ lý và xem lịch sử.'),
                    if (widget.onLogin != null)
                      TextButton(
                        onPressed: widget.onLogin,
                        child: const Text('Đăng nhập'),
                      ),
                  ] else ...[
                    Wrap(
                      spacing: 8,
                      children: [
                        TextButton.icon(
                          onPressed: c.sending || c.outcomeUnknown
                              ? null
                              : c.newSession,
                          icon: const Icon(Icons.add_comment_outlined),
                          label: const Text('Hội thoại mới'),
                        ),
                        TextButton.icon(
                          onPressed: c.loading || c.sending
                              ? null
                              : c.loadSessions,
                          icon: const Icon(Icons.history),
                          label: const Text('Lịch sử'),
                        ),
                      ],
                    ),
                    for (final s in c.sessions)
                      ListTile(
                        dense: true,
                        leading: const Icon(Icons.chat_bubble_outline),
                        title: Text('Hội thoại ${s.id}'),
                        subtitle: Text(s.lastMessageAt ?? s.createdAt),
                        selected: c.sessionId == s.id,
                        onTap:
                            c.sending ||
                                (c.outcomeUnknown &&
                                    c.sessionId != null &&
                                    c.sessionId != s.id)
                            ? null
                            : () => c.openSession(s.id),
                      ),
                    if (c.sessionsMore)
                      TextButton(
                        onPressed: c.loading
                            ? null
                            : () => c.loadSessions(more: true),
                        child: const Text('Xem thêm hội thoại'),
                      ),
                    if (c.sessionId == null &&
                        c.messages.isEmpty &&
                        !c.outcomeUnknown)
                      const Text('Hãy đặt câu hỏi về món ăn để bắt đầu.'),
                    if (c.loading || c.sending)
                      const Center(child: CircularProgressIndicator()),
                    if (c.historyMore)
                      TextButton(
                        onPressed: c.loading
                            ? null
                            : () => c.openSession(c.sessionId!, more: true),
                        child: const Text('Xem tin cũ hơn'),
                      ),
                    for (final message in c.messages.reversed)
                      Card(
                        child: ListTile(
                          leading: Icon(
                            message.role == 'user'
                                ? Icons.person_outline
                                : Icons.smart_toy_outlined,
                          ),
                          title: Text(
                            message.content.isEmpty
                                ? (message.status == 'PENDING'
                                      ? 'Đang xử lý…'
                                      : 'Chưa có phản hồi.')
                                : message.content,
                          ),
                          subtitle: Text(
                            message.role == 'user'
                                ? 'Bạn'
                                : switch (message.status) {
                                    'FAILED' => 'Không thể trả lời',
                                    'FALLBACK' => 'Gợi ý dự phòng',
                                    'PENDING' => 'Đang xử lý',
                                    _ => 'Trợ lý',
                                  },
                          ),
                          trailing: switch (message) {
                            AssistantMessage(
                              role: 'assistant',
                              status: 'FAILED',
                            ) =>
                              TextButton(
                                onPressed: c.sending || c.outcomeUnknown
                                    ? null
                                    : () => c.retryMessage(message),
                                child: const Text('Thử lại'),
                              ),
                            AssistantMessage(role: 'assistant', hasDraft: true)
                                when widget.startCreate != null =>
                              TextButton(
                                onPressed:
                                    openingDraft ||
                                        c.sending ||
                                        c.outcomeUnknown
                                    ? null
                                    : () => _useDraft(message),
                                child: const Text('Dùng bản nháp'),
                              ),
                            _ => null,
                          },
                        ),
                      ),
                    if (c.pendingQuestion != null &&
                        (c.outcomeUnknown || c.sending))
                      ListTile(
                        leading: const Icon(Icons.person_outline),
                        title: Text(c.pendingQuestion!),
                        subtitle: Text(
                          c.sending ? 'Đang gửi…' : 'Câu hỏi đang chờ đối soát',
                        ),
                      ),
                    if (c.outcomeUnknown) ...[
                      const Text(
                        'Chưa xác định được kết quả. Hãy mở hội thoại và kiểm tra lịch sử trước khi gửi tiếp. Chỉ thử lại trên phản hồi lỗi đã xác định.',
                      ),
                      TextButton(
                        onPressed: c.loading || c.sending
                            ? null
                            : c.checkHistory,
                        child: const Text('Kiểm tra lịch sử'),
                      ),
                      TextButton(
                        onPressed: c.loading || c.sending || !c.historyChecked
                            ? null
                            : c.acknowledgeHistory,
                        child: const Text('Đã kiểm tra lịch sử'),
                      ),
                    ] else if (c.failure != null) ...[
                      Text(
                        c.repository == null
                            ? 'Chưa cấu hình kết nối đến máy chủ.'
                            : 'Chưa xử lý được yêu cầu. Vui lòng kiểm tra lại.',
                      ),
                      if (c.sessionId != null)
                        TextButton(
                          onPressed: c.loading ? null : c.checkHistory,
                          child: const Text('Tải lại hội thoại'),
                        ),
                    ],
                  ],
                ],
              ),
            ),
            if (c.failure?.kind != FailureKind.unauthenticated)
              SafeArea(
                child: Padding(
                  padding: const EdgeInsets.all(AppTokens.space12),
                  child: Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: input,
                          enabled:
                              c.repository != null &&
                              !c.sending &&
                              !c.outcomeUnknown,
                          maxLength: 2000,
                          decoration: const InputDecoration(
                            labelText: 'Hỏi về món ăn',
                            counterText: '',
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      FilledButton(
                        onPressed:
                            c.repository == null ||
                                c.sending ||
                                c.outcomeUnknown
                            ? null
                            : () async {
                                final text = input.text;
                                if (text.trim().isEmpty) return;
                                await c.ask(text);
                                if (!mounted) return;
                                if (!c.outcomeUnknown && c.failure == null) {
                                  input.clear();
                                }
                              },
                        child: const Text('Gửi'),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        );
      },
    ),
  );
}

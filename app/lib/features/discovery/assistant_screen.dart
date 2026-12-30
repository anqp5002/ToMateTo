import 'dart:async';

import 'package:flutter/material.dart';

import '../../shared/widgets/brand_header.dart';

import 'package:flutter/services.dart';

import '../../core/theme/app_tokens.dart';
import '../../core/transport/transport_response.dart';
import 'assistant_controller.dart';

class AssistantScreen extends StatefulWidget {
  const AssistantScreen({super.key, required this.repository, this.onDraft});
  final AssistantRepository repository;
  final ValueChanged<JsonMap>? onDraft;
  @override
  State<AssistantScreen> createState() => _AssistantScreenState();
}

class _AssistantScreenState extends State<AssistantScreen> {
  late AssistantController chat = AssistantController(widget.repository);
  final input = TextEditingController();
  final scroll = ScrollController();
  final drafts = <String?, String>{};

  @override
  void initState() {
    super.initState();
    unawaited(chat.refresh());
  }

  @override
  void didUpdateWidget(AssistantScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.repository.api != widget.repository.api ||
        oldWidget.repository.writes != widget.repository.writes) {
      chat.dispose();
      drafts.clear();
      input.clear();
      chat = AssistantController(widget.repository);
      unawaited(chat.refresh());
    }
  }

  @override
  void dispose() {
    chat.dispose();
    input.dispose();
    scroll.dispose();
    super.dispose();
  }

  void _select(String? id) {
    if (chat.writing) return;
    drafts[chat.session] = input.text;
    input.text = drafts[id] ?? '';
    if (scroll.hasClients) scroll.jumpTo(0);
    unawaited(chat.select(id));
  }

  bool get _composing =>
      input.value.composing.isValid && !input.value.composing.isCollapsed;

  Future<void> _send({JsonMap? retry}) async {
    if (chat.busy || _composing) return;
    final old = chat.session;
    final sent = await chat.send(input.text, retry: retry);
    if (!mounted || !sent) return;
    if (retry == null) {
      drafts.remove(old);
      input.clear();
    }
    if (scroll.hasClients) scroll.jumpTo(0);
  }

  Widget _message(JsonMap row) {
    final user = row['role'] == 'user';
    final title = user
        ? 'Bạn'
        : row['status'] == 'FALLBACK'
        ? 'Gợi ý dự phòng'
        : 'Trợ lý';
    final message = switch (row['status']) {
      'PENDING' => 'Đang chờ phản hồi…',
      'FAILED' => 'Trợ lý chưa trả lời được.',
      _ => row['content']?.toString() ?? 'Chưa có dữ liệu.',
    };
    return Align(
      alignment: user ? Alignment.centerRight : Alignment.centerLeft,
      child: FractionallySizedBox(
        widthFactor: 0.86,
        child: Card(
          color: user ? AppTokens.successBackground : AppTokens.surface,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: TextStyle(
                    fontWeight: FontWeight.bold,
                    color: user ? AppTokens.success : AppTokens.brand,
                  ),
                ),
                const SizedBox(height: 6),
                SelectableText(message),
                if (chat.canRefresh(row))
                  TextButton.icon(
                    style: TextButton.styleFrom(
                      minimumSize: const Size.square(48),
                    ),
                    onPressed: chat.busy ? null : () => chat.refresh(),
                    icon: const Icon(Icons.refresh),
                    label: const Text('Kiểm tra lại'),
                  ),
                if (chat.canRetry(row))
                  Tooltip(
                    message: 'Thử lại phản hồi',
                    child: TextButton.icon(
                      onPressed: chat.busy ? null : () => _send(retry: row),
                      icon: const Icon(Icons.replay),
                      label: const Text('Thử lại'),
                    ),
                  ),
                if (chat.canDraft(row) && widget.onDraft != null)
                  Tooltip(
                    message: 'Dùng bản nháp',
                    child: TextButton.icon(
                      onPressed: chat.busy
                          ? null
                          : () async {
                              final draft = await chat.draft(row);
                              if (mounted && draft != null) {
                                widget.onDraft?.call(draft);
                              }
                            },
                      icon: const Icon(Icons.edit_note),
                      label: const Text('Dùng để tạo bài'),
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  static String _formatTimestamp(String? raw) {
    if (raw == null || raw.trim().isEmpty) return '';
    final parsed = DateTime.tryParse(raw.trim());
    if (parsed == null) return raw;
    final local = parsed.toLocal();
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(local.hour)}:${two(local.minute)} · ${two(local.day)}/${two(local.month)}/${local.year}';
  }

  Widget _composer() => Padding(
    padding: const EdgeInsets.all(12),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        Expanded(
          child: Focus(
            onKeyEvent: (node, event) {
              if (event.logicalKey != LogicalKeyboardKey.enter &&
                  event.logicalKey != LogicalKeyboardKey.numpadEnter) {
                return KeyEventResult.ignored;
              }
              if (_composing || HardwareKeyboard.instance.isShiftPressed) {
                return KeyEventResult.ignored;
              }
              if (event is KeyDownEvent) unawaited(_send());
              return KeyEventResult.handled;
            },
            child: TextField(
              controller: input,
              readOnly: chat.writing,
              minLines: 1,
              maxLines: 4,
              keyboardType: TextInputType.multiline,
              textInputAction: TextInputAction.newline,
              decoration: const InputDecoration(hintText: 'Hỏi về món ăn…'),
            ),
          ),
        ),
        const SizedBox(width: 8),
        IconButton.filled(
          tooltip: 'Gửi câu hỏi',
          style: IconButton.styleFrom(minimumSize: const Size.square(48)),
          onPressed: chat.busy
              ? null
              : () {
                  Tooltip.dismissAllToolTips();
                  _send();
                },
          icon: const Icon(Icons.send),
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: chat,
    builder: (context, child) => Scaffold(
      appBar: BrandHeader.forScreen(
        context,
        title: 'Trợ lý món ăn',
        actions: [
          if (chat.session != null)
            IconButton(
              tooltip: 'Lịch sử',
              onPressed: chat.writing ? null : () => _select(null),
              icon: const Icon(Icons.history),
            ),
          IconButton(
            tooltip: 'Tải lại',
            onPressed: chat.busy ? null : () => chat.refresh(),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 820),
            child: Column(
              children: [
                if (chat.busy) const LinearProgressIndicator(),
                if (chat.error != null)
                  Material(
                    color: AppTokens.errorBackground,
                    child: ListTile(
                      title: Text(chat.error!),
                      trailing: TextButton(
                        onPressed: chat.busy ? null : () => chat.refresh(),
                        child: const Text('Tải lại'),
                      ),
                    ),
                  ),
                Padding(
                  padding: const EdgeInsets.all(12),
                  child: Text(
                    chat.session == null
                        ? (chat.rows.isEmpty
                              ? 'Nhập câu hỏi để bắt đầu'
                              : 'Nhập câu hỏi mới hoặc chọn hội thoại cũ')
                        : 'Hội thoại #${chat.session}',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                Expanded(
                  child: chat.rows.isEmpty && chat.next == null
                      ? Center(
                          child: Text(
                            chat.busy
                                ? 'Đang xử lý…'
                                : chat.error != null
                                ? ''
                                : 'Chưa có tin nhắn.',
                          ),
                        )
                      : ListView.builder(
                          key: ValueKey(chat.session),
                          controller: scroll,
                          reverse: chat.session != null,
                          padding: const EdgeInsets.all(12),
                          itemCount:
                              chat.rows.length + (chat.next != null ? 1 : 0),
                          itemBuilder: (context, i) {
                            if (i == chat.rows.length) {
                              return TextButton(
                                onPressed: chat.busy
                                    ? null
                                    : () => chat.refresh(more: true),
                                child: const Text('Tải thêm'),
                              );
                            }
                            final row = chat.rows[i];
                            if (chat.session != null) return _message(row);
                            return Card(
                              child: ListTile(
                                leading: const Icon(Icons.chat_bubble_outline),
                                title: Text('Hội thoại #${row['id']}'),
                                subtitle: Text(
                                  _formatTimestamp(
                                    row['createdAt']?.toString(),
                                  ),
                                ),
                                trailing: const Icon(Icons.chevron_right),
                                onTap: chat.writing
                                    ? null
                                    : () => _select(row['id'] as String),
                              ),
                            );
                          },
                        ),
                ),
                _composer(),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

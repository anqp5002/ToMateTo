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
    final failed = row['status'] == 'FAILED';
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
    return Padding(
      padding: const EdgeInsets.only(bottom: AppTokens.space12),
      child: Align(
        alignment: user ? Alignment.centerRight : Alignment.centerLeft,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: AppTokens.proseMaxWidth),
          child: FractionallySizedBox(
            widthFactor: 0.88,
            child: Container(
              padding: const EdgeInsets.all(AppTokens.space16),
              decoration: BoxDecoration(
                color: failed
                    ? AppTokens.errorBackground
                    : user
                    ? AppTokens.canvasWarm
                    : AppTokens.surface,
                borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                border: Border.all(
                  color: failed
                      ? AppTokens.error.withValues(alpha: 0.3)
                      : AppTokens.border,
                ),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: TextStyle(
                      fontSize: AppTokens.label,
                      fontWeight: FontWeight.w600,
                      color: failed
                          ? AppTokens.error
                          : user
                          ? AppTokens.muted
                          : AppTokens.brand,
                    ),
                  ),
                  const SizedBox(height: 6),
                  SelectableText(
                    message,
                    style: const TextStyle(
                      fontSize: AppTokens.body,
                      height: 1.55,
                      color: AppTokens.ink,
                    ),
                  ),
                  if (chat.canRefresh(row) ||
                      chat.canRetry(row) ||
                      (chat.canDraft(row) && widget.onDraft != null)) ...[
                    const SizedBox(height: AppTokens.space8),
                    Wrap(
                      spacing: AppTokens.space8,
                      runSpacing: AppTokens.space4,
                      children: [
                        if (chat.canRefresh(row))
                          TextButton.icon(
                            style: TextButton.styleFrom(
                              minimumSize: const Size.square(48),
                            ),
                            onPressed: chat.busy ? null : () => chat.refresh(),
                            icon: const Icon(Icons.refresh_rounded, size: 18),
                            label: const Text('Kiểm tra lại'),
                          ),
                        if (chat.canRetry(row))
                          Tooltip(
                            message: 'Thử lại phản hồi',
                            child: TextButton.icon(
                              onPressed: chat.busy
                                  ? null
                                  : () => _send(retry: row),
                              icon: const Icon(Icons.replay_rounded, size: 18),
                              label: const Text('Thử lại'),
                            ),
                          ),
                        if (chat.canDraft(row) && widget.onDraft != null)
                          Tooltip(
                            message: 'Dùng bản nháp',
                            child: OutlinedButton.icon(
                              onPressed: chat.busy
                                  ? null
                                  : () async {
                                      final draft = await chat.draft(row);
                                      if (mounted && draft != null) {
                                        widget.onDraft?.call(draft);
                                      }
                                    },
                              icon: const Icon(
                                Icons.edit_note_rounded,
                                size: 18,
                              ),
                              label: const Text('Dùng để tạo bài'),
                            ),
                          ),
                      ],
                    ),
                  ],
                ],
              ),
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

  Widget _composer() => Container(
    decoration: const BoxDecoration(
      color: AppTokens.surface,
      border: Border(top: BorderSide(color: AppTokens.border)),
    ),
    padding: const EdgeInsets.all(AppTokens.space12),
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
        const SizedBox(width: AppTokens.space8),
        IconButton.filled(
          tooltip: 'Gửi câu hỏi',
          style: IconButton.styleFrom(
            minimumSize: const Size.square(48),
            backgroundColor: AppTokens.brand,
            foregroundColor: AppTokens.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(AppTokens.controlRadius),
            ),
          ),
          onPressed: chat.busy
              ? null
              : () {
                  Tooltip.dismissAllToolTips();
                  _send();
                },
          icon: const Icon(Icons.send_rounded, size: 20),
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: chat,
    builder: (context, child) => Scaffold(
      backgroundColor: AppTokens.canvas,
      appBar: BrandHeader.forScreen(
        context,
        title: 'Trợ lý món ăn',
        actions: [
          if (chat.session != null)
            IconButton(
              tooltip: 'Lịch sử',
              onPressed: chat.writing ? null : () => _select(null),
              icon: const Icon(Icons.history_rounded),
            ),
          IconButton(
            tooltip: 'Tải lại',
            onPressed: chat.busy ? null : () => chat.refresh(),
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 780),
            child: Column(
              children: [
                if (chat.busy) const LinearProgressIndicator(),
                if (chat.error != null)
                  Container(
                    width: double.infinity,
                    color: AppTokens.errorBackground,
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppTokens.space16,
                      vertical: AppTokens.space8,
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: Text(
                            chat.error!,
                            style: const TextStyle(color: AppTokens.error),
                          ),
                        ),
                        TextButton(
                          onPressed: chat.busy ? null : () => chat.refresh(),
                          style: TextButton.styleFrom(
                            foregroundColor: AppTokens.error,
                          ),
                          child: const Text('Tải lại'),
                        ),
                      ],
                    ),
                  ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppTokens.space16,
                    AppTokens.space16,
                    AppTokens.space16,
                    AppTokens.space8,
                  ),
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      chat.session == null
                          ? (chat.rows.isEmpty
                                ? 'Nhập câu hỏi để bắt đầu'
                                : 'Nhập câu hỏi mới hoặc chọn hội thoại cũ')
                          : 'Hội thoại #${chat.session}',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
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
                            style: const TextStyle(color: AppTokens.muted),
                          ),
                        )
                      : ListView.builder(
                          key: ValueKey(chat.session),
                          controller: scroll,
                          reverse: chat.session != null,
                          padding: const EdgeInsets.all(AppTokens.space16),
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
                            return Padding(
                              padding: const EdgeInsets.only(
                                bottom: AppTokens.space8,
                              ),
                              child: Material(
                                color: AppTokens.surface,
                                shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(
                                    AppTokens.controlRadius,
                                  ),
                                  side: const BorderSide(
                                    color: AppTokens.border,
                                  ),
                                ),
                                clipBehavior: Clip.antiAlias,
                                child: ListTile(
                                  leading: const Icon(
                                    Icons.chat_bubble_outline_rounded,
                                    color: AppTokens.brand,
                                  ),
                                  title: Text(
                                    'Hội thoại #${row['id']}',
                                    style: const TextStyle(
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                  subtitle: Text(
                                    _formatTimestamp(
                                      row['createdAt']?.toString(),
                                    ),
                                    style: const TextStyle(
                                      fontSize: AppTokens.label,
                                      color: AppTokens.muted,
                                    ),
                                  ),
                                  trailing: const Icon(
                                    Icons.chevron_right_rounded,
                                    color: AppTokens.muted,
                                  ),
                                  onTap: chat.writing
                                      ? null
                                      : () => _select(row['id'] as String),
                                ),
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

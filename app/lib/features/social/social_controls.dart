import 'package:flutter/material.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/result.dart';
import '../../core/theme/app_tokens.dart';
import 'post_action.dart';

/// Share one controller per author in the current viewer's scope.
/// The host supplies the confirmed follow state and the real mutation.
final class FollowController extends PostAction<bool?> {
  FollowController(this.authorId, bool? following, {this.setFollow})
    : super(following);
  final String authorId;
  final Future<Result<bool>> Function(String authorId, bool follow)? setFollow;

  Future<AppFailure?> toggle() async {
    final send = setFollow;
    final previous = value;
    if (send == null || previous == null) {
      return AppFailure(FailureKind.serviceUnavailable);
    }
    return write(previous, () => send(authorId, !previous));
  }
}

class FollowButton extends StatelessWidget {
  const FollowButton({
    super.key,
    required this.controller,
    required this.viewerId,
    required this.onAuthRequired,
  });
  final FollowController controller;
  final String? viewerId;
  final VoidCallback onAuthRequired;

  @override
  Widget build(BuildContext context) {
    if (controller.authorId == viewerId) return const SizedBox.shrink();
    return ListenableBuilder(
      listenable: controller,
      builder: (context, child) {
        final unavailable =
            viewerId != null &&
            (controller.setFollow == null ||
                controller.value == null ||
                controller.stale);
        return OutlinedButton.icon(
          style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
          icon: Icon(
            controller.value == true
                ? Icons.person_remove_outlined
                : Icons.person_add_alt,
          ),
          label: Text(
            controller.stale
                ? 'Tải lại hồ sơ để kiểm tra'
                : unavailable
                ? 'Chưa thể theo dõi'
                : controller.busy
                ? 'Đang cập nhật…'
                : controller.value == true
                ? 'Bỏ theo dõi'
                : 'Theo dõi',
          ),
          onPressed: unavailable || controller.busy
              ? null
              : () async {
                  if (viewerId == null) {
                    onAuthRequired();
                    return;
                  }
                  final failure = await controller.toggle();
                  if (!context.mounted || failure == null) return;
                  if (failure.kind == FailureKind.unauthenticated) {
                    onAuthRequired();
                    return;
                  }
                  final self =
                      failure.apiCode == 'SELF_FOLLOW' ||
                      failure.fieldErrors.containsValue('SELF_FOLLOW');
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(
                      content: Text(
                        self
                            ? 'Bạn không thể theo dõi chính mình.'
                            : 'Chưa cập nhật được trạng thái theo dõi.',
                      ),
                    ),
                  );
                },
        );
      },
    );
  }
}

typedef ReportSender = Future<Result<bool>> Function(
  String postId,
  String reason,
);

/// The approved reason codes and labels come from the host, never hardcoded.
class ReportDialog extends StatefulWidget {
  const ReportDialog({
    super.key,
    required this.postId,
    required this.reasons,
    required this.send,
    this.onAuthRequired,
  });
  final String postId;
  final Map<String, String> reasons;
  final ReportSender? send;
  final VoidCallback? onAuthRequired;
  @override
  State<ReportDialog> createState() => _ReportDialogState();
}

class _ReportDialogState extends State<ReportDialog> {
  String? reason;
  String? error;
  bool busy = false;
  DateTime? retryAt;

  Future<void> _submit() async {
    final send = widget.send;
    if (busy || reason == null || send == null) return;
    if (retryAt?.isAfter(DateTime.now()) ?? false) return;
    setState(() {
      busy = true;
      error = null;
    });
    AppFailure? failure;
    try {
      final result = await send(widget.postId, reason!);
      if (!mounted) return;
      if (result case Success<bool>(value: true)) {
        Navigator.pop(context, true);
        return;
      }
      if (result case Failure<bool>(failure: final problem)) failure = problem;
    } on Exception {
      failure = AppFailure(FailureKind.outcomeUnknown);
    }
    if (!mounted) return;
    final delay = failure?.retryAfterSeconds;
    if (failure?.kind == FailureKind.unauthenticated &&
        widget.onAuthRequired != null) {
      Navigator.pop(context, false);
      widget.onAuthRequired!();
      return;
    }
    setState(() {
      busy = false;
      if (failure?.kind == FailureKind.rateLimited &&
          delay != null &&
          delay > 0) {
        retryAt = DateTime.now().add(Duration(seconds: delay));
        error = 'Bạn đã đạt giới hạn. Hãy thử lại sau $delay giây.';
      } else {
        error = failure?.kind == FailureKind.rateLimited
            ? 'Bạn đã đạt giới hạn. Hãy thử lại sau.'
            : 'Chưa xác nhận được báo cáo. Lý do đã được giữ lại.';
      }
    });
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !busy,
    child: AlertDialog(
      title: const Text('Báo cáo bài viết'),
      scrollable: true,
      content: SizedBox(
        width: 400,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (widget.send == null || widget.reasons.isEmpty)
              const Text('Báo cáo hiện chưa khả dụng.')
            else
              DropdownButtonFormField<String>(
                decoration: const InputDecoration(labelText: 'Lý do báo cáo'),
                isExpanded: true,
                items: [
                  for (final entry in widget.reasons.entries)
                    DropdownMenuItem(
                      value: entry.key,
                      child: Text(entry.value),
                    ),
                ],
                onChanged: busy ? null : (v) => setState(() => reason = v),
              ),
            if (error != null)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Text(
                  error!,
                  style: const TextStyle(color: AppTokens.error),
                ),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: busy ? null : () => Navigator.pop(context, false),
          child: const Text('Hủy'),
        ),
        FilledButton(
          onPressed: reason == null || busy || widget.send == null
              ? null
              : _submit,
          child: Text(busy ? 'Đang gửi…' : 'Xác nhận gửi'),
        ),
      ],
    ),
  );
}

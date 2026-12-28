import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';

enum FeedbackPhase { loading, empty, error }

final class AsyncFeedback extends StatelessWidget {
  const AsyncFeedback({required this.phase, this.onRetry, super.key});

  final FeedbackPhase phase;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final String text = switch (phase) {
      FeedbackPhase.loading => 'Đang tải…',
      FeedbackPhase.empty => 'Chưa có dữ liệu.',
      FeedbackPhase.error => 'Chưa tải được dữ liệu.',
    };
    return Center(
      child: Semantics(
        liveRegion: true,
        child: Padding(
          padding: const EdgeInsets.all(AppTokens.space24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              if (phase == FeedbackPhase.loading)
                const SizedBox(
                  width: 28,
                  height: 28,
                  child: CircularProgressIndicator(strokeWidth: 2.5),
                )
              else
                Container(
                  width: 48,
                  height: 48,
                  decoration: BoxDecoration(
                    color: phase == FeedbackPhase.error
                        ? AppTokens.errorBackground
                        : AppTokens.canvasWarm,
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                  ),
                  child: Icon(
                    phase == FeedbackPhase.error
                        ? Icons.error_outline_rounded
                        : Icons.inbox_outlined,
                    color: phase == FeedbackPhase.error
                        ? AppTokens.error
                        : AppTokens.muted,
                    size: 24,
                  ),
                ),
              const SizedBox(height: AppTokens.space12),
              Text(
                text,
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontSize: AppTokens.body,
                  fontWeight: FontWeight.w500,
                  color: phase == FeedbackPhase.error
                      ? AppTokens.error
                      : AppTokens.muted,
                ),
              ),
              if (phase == FeedbackPhase.error && onRetry != null)
                Padding(
                  padding: const EdgeInsets.only(top: AppTokens.space12),
                  child: FilledButton(
                    onPressed: onRetry,
                    child: const Text('Thử lại'),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

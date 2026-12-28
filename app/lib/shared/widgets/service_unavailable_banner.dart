import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';

/// Banner thông báo chung khi một microservice tạm thời gián đoạn
/// (`INTEGRATION_UNAVAILABLE` / `FailureKind.serviceUnavailable`).
final class ServiceUnavailableBanner extends StatelessWidget {
  const ServiceUnavailableBanner({
    super.key,
    this.message = defaultMessage,
    this.onRetry,
  });

  static const String defaultMessage =
      'Dịch vụ tạm thời gián đoạn. Vui lòng thử lại sau.';

  final String message;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(
          horizontal: AppTokens.space16,
          vertical: AppTokens.space12,
        ),
        decoration: BoxDecoration(
          color: AppTokens.errorBackground,
          borderRadius: BorderRadius.circular(AppTokens.controlRadius),
          border: Border.all(color: AppTokens.error.withValues(alpha: 0.28)),
        ),
        child: Row(
          children: <Widget>[
            const Icon(
              Icons.cloud_off_outlined,
              size: 20,
              color: AppTokens.error,
            ),
            const SizedBox(width: AppTokens.space12),
            Expanded(
              child: Text(
                message,
                style: const TextStyle(
                  fontSize: 14.5,
                  fontWeight: FontWeight.w500,
                  color: AppTokens.error,
                ),
              ),
            ),
            if (onRetry != null) ...<Widget>[
              const SizedBox(width: AppTokens.space8),
              TextButton(
                onPressed: onRetry,
                style: TextButton.styleFrom(foregroundColor: AppTokens.error),
                child: const Text('Thử lại'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

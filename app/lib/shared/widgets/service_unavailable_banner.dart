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
          horizontal: AppTokens.space12,
          vertical: AppTokens.space8,
        ),
        decoration: BoxDecoration(
          color: AppTokens.errorBackground,
          borderRadius: BorderRadius.circular(AppTokens.controlRadius),
          border: Border.all(color: AppTokens.border),
        ),
        child: Row(
          children: <Widget>[
            const Icon(
              Icons.cloud_off_outlined,
              size: 20,
              color: AppTokens.error,
            ),
            const SizedBox(width: AppTokens.space8),
            Expanded(
              child: Text(
                message,
                style: const TextStyle(
                  fontSize: AppTokens.body,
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

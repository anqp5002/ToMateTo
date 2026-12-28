import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';

final class AppPanel extends StatelessWidget {
  const AppPanel({
    super.key,
    required this.title,
    required this.children,
    this.subtitle,
    this.headerAction,
    this.maxWidth,
  });

  final String title;
  final String? subtitle;
  final List<Widget> children;
  final Widget? headerAction;
  final double? maxWidth;

  @override
  Widget build(BuildContext context) {
    final bool wide = MediaQuery.sizeOf(context).width >= 820;
    final Widget panel = Container(
      margin: const EdgeInsets.all(AppTokens.space12),
      padding: EdgeInsets.all(wide ? AppTokens.space24 : AppTokens.space16),
      decoration: BoxDecoration(
        color: AppTokens.surface,
        borderRadius: BorderRadius.circular(AppTokens.panelRadius),
        border: Border.all(color: AppTokens.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      title,
                      style: TextStyle(
                        fontFamily: AppTokens.headingFont,
                        fontSize: wide
                            ? AppTokens.titleWeb
                            : AppTokens.titleMobile,
                        fontWeight: FontWeight.w700,
                        letterSpacing: -0.4,
                        height: 1.2,
                        color: AppTokens.ink,
                      ),
                    ),
                    if (subtitle != null) ...<Widget>[
                      const SizedBox(height: AppTokens.space4),
                      Text(
                        subtitle!,
                        style: const TextStyle(
                          fontFamily: AppTokens.bodyFont,
                          fontSize: AppTokens.label,
                          color: AppTokens.muted,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              if (headerAction != null) ...<Widget>[
                const SizedBox(width: AppTokens.space12),
                headerAction!,
              ],
            ],
          ),
          const SizedBox(height: AppTokens.space16),
          ...children,
        ],
      ),
    );
    if (maxWidth == null) return panel;
    return Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth!),
        child: panel,
      ),
    );
  }
}

import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../features/content/content_tokens.dart';

final class LabeledField extends StatelessWidget {
  const LabeledField({
    super.key,
    required this.label,
    this.hint,
    this.helper,
    this.error,
    this.minLines = 1,
    this.maxLines,
    this.controller,
    this.validator,
    this.enabled = true,
    this.fieldKey,
  });

  final String label;
  final String? hint;
  final String? helper;
  final String? error;
  final int minLines;
  final int? maxLines;
  final TextEditingController? controller;
  final String? Function(String?)? validator;
  final bool enabled;
  final Key? fieldKey;

  static const double _textareaMinHeight = 76.0;

  @override
  Widget build(BuildContext context) {
    final int? effectiveMaxLines = maxLines ?? (minLines > 1 ? null : 1);
    final double minHeight = minLines > 1
        ? _textareaMinHeight
        : AppTokens.minTouch;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Text(
          label,
          style: const TextStyle(
            fontFamily: AppTokens.bodyFont,
            fontSize: 14.5,
            fontWeight: FontWeight.w600,
            color: AppTokens.ink,
          ),
        ),
        const SizedBox(height: AppTokens.space8),
        TextFormField(
          autocorrect: false,
          enableSuggestions: false,
          key: fieldKey,
          controller: controller,
          validator: validator,
          enabled: enabled,
          minLines: minLines,
          maxLines: effectiveMaxLines,
          style: const TextStyle(
            fontFamily: AppTokens.bodyFont,
            fontSize: AppTokens.body,
            height: 1.5,
            color: AppTokens.ink,
          ),
          decoration: InputDecoration(
            hintText: hint,
            hintStyle: const TextStyle(
              fontFamily: AppTokens.bodyFont,
              color: ContentTokens.placeholder,
              fontSize: AppTokens.body,
            ),
            helperText: helper,
            helperStyle: const TextStyle(
              fontFamily: AppTokens.bodyFont,
              color: AppTokens.muted,
              fontSize: AppTokens.label,
            ),
            errorText: error,
            errorStyle: const TextStyle(
              fontFamily: AppTokens.bodyFont,
              color: AppTokens.error,
              fontSize: AppTokens.label,
              fontWeight: FontWeight.w500,
            ),
            filled: true,
            fillColor: AppTokens.surface,
            constraints: BoxConstraints(minHeight: minHeight),
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 14,
              vertical: AppTokens.space12,
            ),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(AppTokens.controlRadius),
              borderSide: const BorderSide(color: AppTokens.controlBorder),
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(AppTokens.controlRadius),
              borderSide: const BorderSide(color: AppTokens.controlBorder),
            ),
          ),
        ),
      ],
    );
  }
}

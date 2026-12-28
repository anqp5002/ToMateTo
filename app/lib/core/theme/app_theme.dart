import 'package:flutter/material.dart';

import 'app_tokens.dart';

ThemeData buildAppTheme() {
  const colors = ColorScheme.light(
    primary: AppTokens.brand,
    onPrimary: AppTokens.surface,
    primaryContainer: AppTokens.brandSoft,
    onPrimaryContainer: AppTokens.brand,
    secondary: AppTokens.ink,
    onSecondary: AppTokens.surface,
    secondaryContainer: AppTokens.canvasWarm,
    onSecondaryContainer: AppTokens.ink,
    tertiary: AppTokens.success,
    onTertiary: AppTokens.surface,
    tertiaryContainer: AppTokens.successBackground,
    onTertiaryContainer: AppTokens.success,
    surface: AppTokens.surface,
    onSurface: AppTokens.ink,
    outline: AppTokens.controlBorder,
    outlineVariant: AppTokens.border,
    error: AppTokens.error,
    onError: AppTokens.surface,
    errorContainer: AppTokens.errorBackground,
    onErrorContainer: AppTokens.error,
    onSurfaceVariant: AppTokens.muted,
    inverseSurface: AppTokens.ink,
    onInverseSurface: AppTokens.surface,
    inversePrimary: AppTokens.surface,
  );
  final shape = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(AppTokens.controlRadius),
  );
  final ThemeData theme = ThemeData(
    useMaterial3: true,
    fontFamily: AppTokens.bodyFont,
    colorScheme: colors,
    scaffoldBackgroundColor: AppTokens.canvas,
    appBarTheme: const AppBarTheme(
      backgroundColor: AppTokens.surface,
      foregroundColor: AppTokens.ink,
      elevation: 0,
      scrolledUnderElevation: 0,
      surfaceTintColor: Colors.transparent,
      centerTitle: false,
      shape: Border(bottom: BorderSide(color: AppTokens.border)),
      titleTextStyle: TextStyle(
        fontFamily: AppTokens.headingFont,
        fontSize: 21,
        fontWeight: FontWeight.w700,
        letterSpacing: -0.3,
        color: AppTokens.ink,
      ),
      iconTheme: IconThemeData(color: AppTokens.ink, size: 22),
    ),
    dividerTheme: const DividerThemeData(
      color: AppTokens.border,
      thickness: 1,
      space: 1,
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: ButtonStyle(
        minimumSize: const WidgetStatePropertyAll<Size>(
          Size(AppTokens.minTouch, AppTokens.minTouch),
        ),
        elevation: const WidgetStatePropertyAll<double>(0),
        shape: WidgetStatePropertyAll<OutlinedBorder>(shape),
        padding: const WidgetStatePropertyAll<EdgeInsetsGeometry>(
          EdgeInsets.symmetric(horizontal: 18, vertical: 10),
        ),
        backgroundColor: WidgetStateProperty.resolveWith<Color?>((states) {
          if (states.contains(WidgetState.disabled)) {
            return AppTokens.border;
          }
          if (states.contains(WidgetState.hovered) ||
              states.contains(WidgetState.pressed)) {
            return AppTokens.brandHover;
          }
          return AppTokens.brand;
        }),
        foregroundColor: WidgetStateProperty.resolveWith<Color?>((states) {
          if (states.contains(WidgetState.disabled)) {
            return AppTokens.muted;
          }
          return AppTokens.surface;
        }),
        textStyle: const WidgetStatePropertyAll<TextStyle>(
          TextStyle(
            fontFamily: AppTokens.bodyFont,
            fontSize: AppTokens.body,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: ButtonStyle(
        minimumSize: const WidgetStatePropertyAll<Size>(
          Size(AppTokens.minTouch, AppTokens.minTouch),
        ),
        elevation: const WidgetStatePropertyAll<double>(0),
        shape: WidgetStatePropertyAll<OutlinedBorder>(shape),
        padding: const WidgetStatePropertyAll<EdgeInsetsGeometry>(
          EdgeInsets.symmetric(horizontal: 16, vertical: 10),
        ),
        backgroundColor: WidgetStateProperty.resolveWith<Color?>((states) {
          if (states.contains(WidgetState.hovered) ||
              states.contains(WidgetState.pressed)) {
            return AppTokens.canvasWarm;
          }
          return AppTokens.surface;
        }),
        foregroundColor: WidgetStateProperty.resolveWith<Color?>((states) {
          if (states.contains(WidgetState.disabled)) {
            return AppTokens.muted;
          }
          return AppTokens.ink;
        }),
        side: WidgetStateProperty.resolveWith<BorderSide?>((states) {
          if (states.contains(WidgetState.hovered)) {
            return const BorderSide(color: AppTokens.ink);
          }
          if (states.contains(WidgetState.disabled)) {
            return const BorderSide(color: AppTokens.border);
          }
          return const BorderSide(color: AppTokens.controlBorder);
        }),
        textStyle: const WidgetStatePropertyAll<TextStyle>(
          TextStyle(
            fontFamily: AppTokens.bodyFont,
            fontSize: AppTokens.body,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        minimumSize: const Size(AppTokens.minTouch, AppTokens.minTouch),
        foregroundColor: AppTokens.ink,
        overlayColor: AppTokens.ink.withValues(alpha: 0.05),
        shape: shape,
        textStyle: const TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: AppTokens.body,
          fontWeight: FontWeight.w600,
        ),
      ),
    ),
    iconButtonTheme: IconButtonThemeData(
      style: IconButton.styleFrom(
        minimumSize: const Size(AppTokens.minTouch, AppTokens.minTouch),
        foregroundColor: AppTokens.ink,
        hoverColor: AppTokens.canvasWarm,
        highlightColor: AppTokens.canvasWarm,
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: AppTokens.surface,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      labelStyle: const TextStyle(
        fontFamily: AppTokens.bodyFont,
        color: AppTokens.muted,
        fontSize: AppTokens.label,
        fontWeight: FontWeight.w500,
      ),
      helperStyle: const TextStyle(
        fontFamily: AppTokens.bodyFont,
        color: AppTokens.muted,
        fontSize: AppTokens.label,
      ),
      errorStyle: const TextStyle(
        fontFamily: AppTokens.bodyFont,
        color: AppTokens.error,
        fontSize: AppTokens.label,
        fontWeight: FontWeight.w500,
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        borderSide: const BorderSide(color: AppTokens.controlBorder),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        borderSide: const BorderSide(
          color: AppTokens.focus,
          width: AppTokens.focusWidth,
        ),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        borderSide: const BorderSide(color: AppTokens.error),
      ),
      focusedErrorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        borderSide: const BorderSide(
          color: AppTokens.error,
          width: AppTokens.focusWidth,
        ),
      ),
    ),
    cardTheme: CardThemeData(
      color: AppTokens.surface,
      elevation: 0,
      shadowColor: Colors.transparent,
      surfaceTintColor: Colors.transparent,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppTokens.panelRadius),
        side: const BorderSide(color: AppTokens.border),
      ),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: AppTokens.canvasWarm,
      selectedColor: AppTokens.brandSoft,
      checkmarkColor: AppTokens.brand,
      labelStyle: const TextStyle(
        fontFamily: AppTokens.bodyFont,
        fontSize: AppTokens.chipSize,
        fontWeight: FontWeight.w500,
        color: AppTokens.ink,
      ),
      secondaryLabelStyle: const TextStyle(
        fontFamily: AppTokens.bodyFont,
        fontSize: AppTokens.chipSize,
        fontWeight: FontWeight.w600,
        color: AppTokens.brand,
      ),
      side: const BorderSide(color: AppTokens.border),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppTokens.chipRadius),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: AppTokens.surface,
      elevation: 0,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppTokens.panelRadius),
        side: const BorderSide(color: AppTokens.border),
      ),
      titleTextStyle: const TextStyle(
        fontFamily: AppTokens.headingFont,
        fontSize: 21,
        fontWeight: FontWeight.w700,
        color: AppTokens.ink,
      ),
      contentTextStyle: const TextStyle(
        fontFamily: AppTokens.bodyFont,
        fontSize: AppTokens.body,
        height: 1.55,
        color: AppTokens.ink,
      ),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: AppTokens.surface,
      elevation: 0,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(
          top: Radius.circular(AppTokens.panelRadius),
        ),
        side: BorderSide(color: AppTokens.border),
      ),
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: AppTokens.ink,
      contentTextStyle: const TextStyle(
        fontFamily: AppTokens.bodyFont,
        fontSize: 14,
        color: AppTokens.surface,
      ),
      actionTextColor: AppTokens.imageWarmStart,
      behavior: SnackBarBehavior.floating,
      elevation: 2,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
      ),
    ),
    listTileTheme: ListTileThemeData(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
      ),
      iconColor: AppTokens.muted,
      selectedColor: AppTokens.brand,
      selectedTileColor: AppTokens.brandSoft,
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(
      color: AppTokens.brand,
      linearTrackColor: AppTokens.border,
    ),
  );
  return theme.copyWith(
    textTheme: theme.textTheme.merge(
      const TextTheme(
        displaySmall: TextStyle(
          fontFamily: AppTokens.headingFont,
          fontSize: 34,
          fontWeight: FontWeight.w700,
          letterSpacing: -0.6,
          height: 1.18,
          color: AppTokens.ink,
        ),
        headlineLarge: TextStyle(
          fontFamily: AppTokens.headingFont,
          fontSize: AppTokens.titleWeb,
          fontWeight: FontWeight.w700,
          letterSpacing: -0.5,
          height: 1.2,
          color: AppTokens.ink,
        ),
        headlineMedium: TextStyle(
          fontFamily: AppTokens.headingFont,
          fontSize: AppTokens.titleMobile,
          fontWeight: FontWeight.w700,
          letterSpacing: -0.4,
          height: 1.22,
          color: AppTokens.ink,
        ),
        headlineSmall: TextStyle(
          fontFamily: AppTokens.headingFont,
          fontSize: AppTokens.brandSize,
          fontWeight: FontWeight.w700,
          letterSpacing: -0.3,
          color: AppTokens.ink,
        ),
        titleLarge: TextStyle(
          fontFamily: AppTokens.headingFont,
          fontSize: AppTokens.section,
          fontWeight: FontWeight.w700,
          letterSpacing: -0.25,
          height: 1.28,
          color: AppTokens.ink,
        ),
        titleMedium: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: 16.5,
          fontWeight: FontWeight.w600,
          height: 1.35,
          color: AppTokens.ink,
        ),
        titleSmall: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: 14.5,
          fontWeight: FontWeight.w600,
          color: AppTokens.ink,
        ),
        bodyLarge: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: AppTokens.body,
          fontWeight: FontWeight.w400,
          height: 1.55,
          color: AppTokens.ink,
        ),
        bodyMedium: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: AppTokens.body,
          fontWeight: FontWeight.w400,
          height: 1.55,
          color: AppTokens.ink,
        ),
        bodySmall: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: AppTokens.label,
          fontWeight: FontWeight.w400,
          height: 1.5,
          color: AppTokens.muted,
        ),
        labelLarge: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: AppTokens.body,
          fontWeight: FontWeight.w600,
          color: AppTokens.ink,
        ),
        labelMedium: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: AppTokens.label,
          fontWeight: FontWeight.w500,
          color: AppTokens.muted,
        ),
        labelSmall: TextStyle(
          fontFamily: AppTokens.bodyFont,
          fontSize: AppTokens.chipSize,
          fontWeight: FontWeight.w500,
          color: AppTokens.muted,
        ),
      ),
    ),
  );
}

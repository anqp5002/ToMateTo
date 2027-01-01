import 'package:flutter/material.dart';

abstract final class AppTokens {
  // Typography families (bundled locally in assets/fonts, full Vietnamese support)
  static const String headingFont = 'BeVietnamPro';
  static const String bodyFont = 'BeVietnamPro';

  // Food photography, navy ink, orange accents. Keep dark orange for accessible text.
  static const Color brand = Color(0xFFB84208);
  static const Color accent = Color(0xFFFF7622);
  static const Color selected = Color(0xFFFFD27C);
  static const Color brandHover = Color(0xFF983306);
  static const Color brandSoft = Color(0xFFFFF1E6);
  static const Color ink = Color(0xFF181C2E);
  static const Color muted = Color(0xFF5C6374);
  static const Color canvas = Color(0xFFFFFFFF);
  static const Color canvasWarm = Color(0xFFF4F5F7);
  static const Color surface = Color(0xFFFFFFFF);
  static const Color border = Color(0xFFE9ECF0);
  static const Color borderStrong = Color(0xFFD8DDE6);
  static const Color controlBorder = Color(0xFF888E9D);
  static const Color error = Color(0xFF9F261F);
  static const Color errorBackground = Color(0xFFFBE8E5);
  static const Color success = Color(0xFF225C43);
  static const Color successBackground = Color(0xFFE8F1EA);
  static const Color focus = brand;
  static const Color imageWarmStart = Color(0xFFE6AA74);
  static const Color imageWarmEnd = Color(0xFFA6422F);
  static const Color imageGoldStart = Color(0xFFE9C780);
  static const Color imageGoldEnd = Color(0xFF947247);

  // Type scale (clear heading vs body contrast)
  static const double titleWeb = 32;
  static const double titleMobile = 23;
  static const double brandSize = 22;
  static const double section = 19;
  static const double body = 15.5;
  static const double chipSize = 13.5;
  static const double label = 13;

  // Spacing & Geometry (Outer radius 16 -> Inner radius 10/12)
  static const double space4 = 4, space8 = 8, space12 = 12;
  static const double space16 = 16, space24 = 24, space32 = 32;
  static const double innerRadius = 10;
  static const double controlRadius = 12, panelRadius = 14, chipRadius = 99;
  static const double minTouch = 48;
  static const double focusWidth = 3;
  static const double maxContentWidth = 1120;
  static const double proseMaxWidth = 640;
  static const double feedImageHeight = 144, suggestionImageHeight = 176;

  // Restrained motion timings (ease-out, zero bounce, zero hover scale)
  static const Duration hoverDuration = Duration(milliseconds: 170);
  static const Duration entranceDuration = Duration(milliseconds: 260);
}

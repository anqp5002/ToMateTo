import 'package:flutter/material.dart';

abstract final class AppTokens {
  // Typography families (bundled locally in assets/fonts, full Vietnamese support)
  static const String headingFont = 'Fraunces';
  static const String bodyFont = 'BeVietnamPro';

  // Core 60-30-10 Editorial Warm Culinary palette (DOC 6.3-B)
  static const Color brand = Color(0xFFA52D20);
  static const Color brandHover = Color(0xFF8C2419);
  static const Color brandSoft = Color(0xFFF9ECE8);
  static const Color ink = Color(0xFF231E19);
  static const Color muted = Color(0xFF62584F);
  static const Color canvas = Color(0xFFF6F1EA);
  static const Color canvasWarm = Color(0xFFEEE6DB);
  static const Color surface = Color(0xFFFFFDF9);
  static const Color border = Color(0xFFE7DCD0);
  static const Color borderStrong = Color(0xFFCEBFB0);
  static const Color controlBorder = Color(0xFFA79789);
  static const Color error = Color(0xFF9F261F);
  static const Color errorBackground = Color(0xFFFBE8E5);
  static const Color success = Color(0xFF225C43);
  static const Color successBackground = Color(0xFFE8F1EA);
  static const Color focus = Color(0xFF145CC4);
  static const Color imageWarmStart = Color(0xFFE6AA74);
  static const Color imageWarmEnd = Color(0xFFA6422F);
  static const Color imageGoldStart = Color(0xFFE9C780);
  static const Color imageGoldEnd = Color(0xFF947247);

  // Type scale (clear heading vs body contrast)
  static const double titleWeb = 32;
  static const double titleMobile = 28;
  static const double brandSize = 22;
  static const double section = 21;
  static const double body = 15.5;
  static const double chipSize = 13.5;
  static const double label = 13;

  // Spacing & Geometry (Outer radius 16 -> Inner radius 10/12)
  static const double space4 = 4, space8 = 8, space12 = 12;
  static const double space16 = 16, space24 = 24, space32 = 32;
  static const double innerRadius = 10;
  static const double controlRadius = 12, panelRadius = 16, chipRadius = 99;
  static const double minTouch = 44;
  static const double focusWidth = 3;
  static const double maxContentWidth = 1120;
  static const double proseMaxWidth = 640;
  static const double feedImageHeight = 144, suggestionImageHeight = 176;

  // Restrained motion timings (ease-out, zero bounce, zero hover scale)
  static const Duration hoverDuration = Duration(milliseconds: 170);
  static const Duration entranceDuration = Duration(milliseconds: 260);
}

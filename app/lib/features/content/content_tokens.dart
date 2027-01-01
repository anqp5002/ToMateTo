import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';

abstract final class ContentTokens {
  static const Color white = Color(0xFFFFFFFF);
  static const Color chipBackground = AppTokens.canvasWarm;
  static const Color placeholder = Color(0xFF757575);
  static const List<Color> imageWarm = <Color>[
    AppTokens.imageWarmStart,
    AppTokens.imageWarmEnd,
  ];
  static const List<Color> imageGold = <Color>[
    AppTokens.imageGoldStart,
    AppTokens.imageGoldEnd,
  ];
  static const double fieldGap = 10.0;
  static const double buttonHeight = 44.0;
  static const double headerHeight = 61.0;
}

// Single entry point for Flutter Web on Windows. Nested paths lose their
// separators in the test selector. VM discovery still runs each suite once.
import 'package:flutter_test/flutter_test.dart';

import 'assistant_errors_test.dart' as assistant;
import 'features/discovery/web_discovery_test.dart' as discovery;
import 'features/discovery/web_handoff_test.dart' as handoff;
import 'features/notifications/notification_screen_test.dart' as notices;
import 'features/social/web_social_test.dart' as social;
import 'features/social/like_button_test.dart' as likes;

import 'web_recovery_test.dart' as recovery;

void main() {
  group('recovery', recovery.main);
  group('assistant', assistant.main);
  group('discovery', discovery.main);
  group('handoff', handoff.main);
  group('notices', notices.main);
  group('social', social.main);
  group('likes', likes.main);
}

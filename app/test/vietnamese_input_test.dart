import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/core/navigation/navigation_context.dart';
import 'package:tomateto/core/session/session_store.dart';
import 'package:tomateto/core/theme/app_theme.dart';
import 'package:tomateto/core/theme/app_tokens.dart';
import 'package:tomateto/features/auth/auth_screen.dart';
import 'package:tomateto/features/auth/recovery_screen.dart';
import 'package:tomateto/features/auth/session_controller.dart';
import 'package:tomateto/features/content_screens.dart';
import 'package:tomateto/features/discovery/search_repository.dart';
import 'package:tomateto/features/discovery/search_screen.dart';
import 'package:tomateto/features/social/collection_detail_screen.dart';
import 'package:tomateto/features/social/collection_list_screen.dart';
import 'package:tomateto/features/social/social_models.dart';
import 'package:tomateto/features/social/social_repository.dart';
import 'package:tomateto/repositories/content_repository.dart';

import 'content_test.dart' show FakeGateway, fixture;
import 'features/social/fake_social_transport.dart';

void main() {
  for (final screen in [
    'login',
    'register',
    'recovery',
    'search',
    'compose',
    'edit',
    'create collection',
    'rename collection',
  ]) {
    testWidgets(
      '$screen keeps text readable and preserves Vietnamese IME updates',
      (tester) async {
        final fake = FakeSocialTransport();
        if (screen.endsWith('collection')) {
          fake.enqueueData({
            (screen.startsWith('create')
                ? 'myCollections'
                : 'collectionItems'): {
              'edges': [],
              'pageInfo': {'endCursor': null, 'hasNextPage': false},
            },
          });
        }
        final social = SocialRepository(fake.transport);
        final session = SessionController(null, MemorySessionStore());
        final list = CollectionListController(social);
        final detail = CollectionDetailController(
          repository: social,
          collection: const CollectionSummary(
            id: '2',
            name: 'Bún',
            isDefault: false,
            itemCount: 0,
          ),
        );
        addTearDown(session.dispose);
        addTearDown(list.dispose);
        addTearDown(detail.dispose);
        final home = switch (screen) {
          'login' || 'register' => AuthScreen(
            session: session,
            navigation: NavigationContext(),
            register: screen == 'register',
          ),
          'recovery' => RecoveryScreen(transport: fake.transport),
          'search' => DiscoverySearchScreen(
            repository: DiscoverySearchRepository(fake.transport),
          ),
          'compose' => ComposeScreen(gateway: FakeGateway()),
          'edit' => EditPostScreen(post: fixture('1'), gateway: FakeGateway()),
          'create collection' => CollectionListScreen(controller: list),
          _ => CollectionDetailScreen(controller: detail),
        };
        await tester.pumpWidget(
          MaterialApp(theme: buildAppTheme(), home: home),
        );
        await tester.pumpAndSettle();
        if (screen.endsWith('collection')) {
          final action = screen.split(' ').first;
          await tester.tap(find.byKey(Key('${action}_collection_button')));
          await tester.pumpAndSettle();
        }
        final inputs = find.byType(EditableText);
        expect(inputs, findsWidgets);
        for (final field in tester.widgetList<EditableText>(inputs)) {
          expect(field.style.color, AppTokens.ink);
          expect(field.autocorrect, isFalse);
          expect(field.enableSuggestions, isFalse);
        }
        final input = inputs.at(screen == 'register' ? 1 : 0);
        await tester.showKeyboard(input);
        for (final word in ['Hi', 'Hiê', 'Hiếu', 'chào', 'Phở bò', 'Bún đậu']) {
          final value = TextEditingValue(
            text: '$word Hà Nội',
            selection: TextSelection.collapsed(offset: word.length),
            composing: TextRange(start: 0, end: word.length),
          );
          tester.testTextInput.updateEditingValue(value);
          await tester.pump();
          expect(tester.widget<EditableText>(input).controller.value, value);
        }
      },
    );
  }
  testWidgets('avatar keeps Vietnamese combining marks', (tester) async {
    const initial = 'A\u0302\u0301';
    final post = PostData({
      ...fixture('1').json,
      'author': <String, Object?>{'id': '1', 'displayName': '${initial}n'},
    });
    await tester.pumpWidget(
      MaterialApp(
        theme: buildAppTheme(),
        home: Scaffold(
          body: SingleChildScrollView(
            child: PostCard(post: post, onOpen: () {}),
          ),
        ),
      ),
    );
    expect(find.text(initial), findsOneWidget);
  });
}

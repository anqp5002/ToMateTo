import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tomateto/core/transport/graphql_transport.dart';
import 'package:tomateto/features/discovery/assistant_controller.dart';
import 'package:tomateto/features/discovery/assistant_screen.dart';
import 'package:tomateto/features/discovery/discovery_panels.dart';
import 'package:tomateto/features/discovery/discovery_repository.dart';
import 'package:tomateto/features/discovery/places_map.dart';
import 'package:tomateto/features/discovery/search_screen.dart';
import 'package:tomateto/features/discovery/search_repository.dart';

import '../social/fake_social_transport.dart';

Map<String, Object> history(String id, String content) => {
  'assistantHistory': {
    'edges': [
      {
        'node': {
          'id': id,
          'role': 'assistant',
          'status': 'OK',
          'content': content,
        },
      },
    ],
  },
};

Widget wrap(Widget child) => MaterialApp(
  home: Scaffold(body: SingleChildScrollView(child: child)),
);

void main() {
  testWidgets(
    'assistant hides empty sessions and allows loading older history',
    (tester) async {
      final fake = FakeSocialTransport()
        ..enqueueData({
          'assistantSessions': {
            'edges': [
              {
                'node': {'id': '9', 'lastMessageAt': null},
              },
            ],
            'pageInfo': {'hasNextPage': true, 'endCursor': 'older'},
          },
        })
        ..enqueueData({
          'assistantSessions': {
            'edges': [
              {
                'node': {'id': '4', 'lastMessageAt': '2026-12-26T12:00:00Z'},
              },
            ],
            'pageInfo': {'hasNextPage': false},
          },
        });
      await tester.pumpWidget(
        MaterialApp(
          home: AssistantScreen(
            repository: AssistantRepository(fake.transport),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Hội thoại #9'), findsNothing);
      await tester.tap(find.text('Tải thêm'));
      await tester.pumpAndSettle();

      expect(find.text('Hội thoại #4'), findsOneWidget);
      expect(fake.calls.last.variables['page'], {'after': 'older'});
    },
  );
  testWidgets('random dish retries a repeat once and keeps a valid result', (
    tester,
  ) async {
    Map<String, Object> dish(String name) => {
      'randomDish': {
        'state': 'READY',
        'dish': {'name': name},
      },
    };

    final fake = FakeSocialTransport()
      ..enqueueData(dish('Cơm tấm'))
      ..enqueueData(dish('Cơm tấm'))
      ..enqueueData(dish('Bún bò'))
      ..enqueueData(dish('Bún bò'))
      ..enqueueData(dish('Bún bò'));
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: RandomDishPanel(
            repository: DiscoveryRepository(fake.transport),
            onDish: (_) {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Cơm tấm'), findsOneWidget);
    expect(fake.calls, hasLength(1));

    await tester.tap(find.text('Chọn món khác'));
    await tester.pumpAndSettle();
    expect(find.text('Bún bò'), findsOneWidget);
    expect(fake.calls, hasLength(3));

    await tester.tap(find.text('Chọn món khác'));
    await tester.pumpAndSettle();
    expect(find.text('Bún bò'), findsOneWidget);
    expect(find.text('Chưa chọn được món khác.'), findsOneWidget);
    expect(fake.calls, hasLength(5));
  });
  testWidgets(
    'Default 15s transport: a 20s answer is recovered by reading history, never resending',
    (t) async {
      Map<String, Object> reply(String status) => {
        'assistantHistory': {
          'edges': [
            {
              'node': {
                'id': 'm',
                'role': 'assistant',
                'status': status,
                'content': 'Phở',
              },
            },
          ],
        },
      };
      final fake = FakeSocialTransport()
        ..enqueueData(history('old', 'old'))
        ..enqueueHandler((_) async {
          await Future<void>.delayed(const Duration(seconds: 20));
          return http.Response(
            jsonEncode({
              'data': {
                'askAssistant': {'sessionId': 's'},
              },
            }),
            200,
          );
        })
        ..enqueueData(reply('PENDING'))
        ..enqueueData(reply('OK'));
      expect(fake.transport.timeout, const Duration(seconds: 15));
      final c = AssistantController(AssistantRepository(fake.transport));
      addTearDown(c.dispose);
      final initial = c.select('s');
      await t.pump();
      await initial;
      final send = c.send('Phở');
      await t.pump();
      await t.pump(const Duration(seconds: 15));
      expect(await send, isFalse);
      expect(c.error, contains('Quá thời gian'));
      expect(c.rows.single['status'], 'PENDING');
      await t.pump(const Duration(seconds: 11));
      expect(c.rows.single['status'], 'OK');
      expect(c.error, isNull);
      expect(
        fake.calls.where((call) => call.query.contains('askAssistant')),
        hasLength(1),
      );
    },
  );

  testWidgets(
    'Dedicated write transport receives a 20s reply, reads keep the default timeout',
    (t) async {
      final fake = FakeSocialTransport();
      final writes = GraphQLTransport(
        endpoint: fake.transport.endpoint,
        session: fake.session,
        timeout: const Duration(seconds: 35),
        client: MockClient((_) async {
          await Future<void>.delayed(const Duration(seconds: 20));
          return http.Response(
            jsonEncode({
              'data': {
                'askAssistant': {'sessionId': 'ok'},
              },
            }),
            200,
          );
        }),
      );
      final answer = AssistantRepository(
        fake.transport,
        writes: writes,
      ).send(null, 'Phở', null);
      await t.pump();
      await t.pump(const Duration(seconds: 20));
      expect(await answer, 'ok');
      expect(fake.transport.timeout, const Duration(seconds: 15));
    },
  );

  test(
    'Retry uses the confirmed ID and status in the active session',
    () async {
      final fake = FakeSocialTransport()
        ..enqueueData({
          'assistantHistory': {
            'edges': [
              {
                'node': {'id': 'm', 'role': 'assistant', 'status': 'FAILED'},
              },
            ],
          },
        })
        ..enqueueData(history('m', 'ok'))
        ..enqueueData(history('another', 'ok'));
      final c = AssistantController(AssistantRepository(fake.transport));
      addTearDown(c.dispose);
      await c.select('s');
      final copy = {...c.rows.single};
      expect(c.canRetry(copy), isTrue);
      await c.refresh();
      expect(c.canRetry(copy), isFalse);
      await c.select('new');
      expect(c.canRetry(copy), isFalse);
    },
  );

  testWidgets(
    'Five edits do not send until submit and a late error cannot overwrite a filter',
    (t) async {
      final pending = Completer<http.Response>();
      final fake = FakeSocialTransport()
        ..enqueueHandler((_) => pending.future)
        ..enqueueData({
          'search': {
            'edges': [
              {
                'node': {
                  'restaurant': {'name': 'Quán A'},
                },
              },
            ],
          },
        });
      await t.pumpWidget(
        MaterialApp(
          home: DiscoverySearchScreen(
            repository: DiscoverySearchRepository(fake.transport),
          ),
        ),
      );
      for (final q in ['p', 'ph', 'pho', 'phở', 'phở gà']) {
        await t.enterText(find.byType(TextField), q);
      }
      await t.pump(const Duration(milliseconds: 300));
      expect(fake.calls, isEmpty);
      await t.testTextInput.receiveAction(TextInputAction.search);
      await t.pump();
      expect(fake.calls, hasLength(1));
      await t.tap(find.widgetWithText(ChoiceChip, 'Quán'));
      await t.pumpAndSettle();
      pending.completeError(http.ClientException('offline'));
      await t.pumpAndSettle();
      expect(fake.calls, hasLength(2));
      expect(find.text('Quán A'), findsOneWidget);
      expect(find.textContaining('Thử lại'), findsNothing);
    },
  );

  testWidgets('Overlapping map markers keep all choices accessible', (t) async {
    String? result;
    await t.pumpWidget(
      wrap(
        SizedBox(
          height: 300,
          child: PlacesMap(
            places: [
              for (final name in ['A', 'B'])
                (
                  name: name,
                  distance: 120,
                  location: (latitude: 1.0, longitude: 2.0),
                ),
            ],
            onSearch: (v) => result = v,
          ),
        ),
      ),
    );
    final group = find.byTooltip('Chọn trong 2 quán gần nhau');
    expect(t.getSize(group).width, greaterThanOrEqualTo(48));
    await t.tap(group);
    await t.pumpAndSettle();
    await t.tap(find.text('2. B'));
    await t.pumpAndSettle();
    expect(result, 'B');
  });

  testWidgets('Nearby at the 50 row cap gives an explicit notice', (t) async {
    final fake = FakeSocialTransport()
      ..enqueueData({
        'nearbyPlaces': {
          'usedDefaultLocation': true,
          'places': [
            for (int i = 0; i < 51; i++)
              {'name': 'Quán $i', 'distanceMeters': i},
          ],
        },
      });
    await t.pumpWidget(
      wrap(
        NearbyPanel(
          repository: DiscoveryRepository(fake.transport),
          onSearch: (_) {},
        ),
      ),
    );
    await t.pumpAndSettle();
    expect(find.textContaining('50 quán gần nhất'), findsOneWidget);
    expect(find.text('Quán 50'), findsNothing);
  });

  testWidgets('A slow assistant times out after 30 seconds without resending', (
    t,
  ) async {
    final pending = Completer<http.Response>();
    var attempts = 0;
    final api = GraphQLTransport(
      endpoint: Uri.parse('http://localhost/graphql'),
      client: MockClient((_) {
        attempts++;
        return pending.future;
      }),
      session: FakeSocialTransport().session,
      timeout: const Duration(seconds: 40),
    );
    final result = expectLater(
      AssistantRepository(api).send(null, 'Phở', null),
      throwsA(isA<TimeoutException>()),
    );
    await t.pump();
    await t.pump(const Duration(seconds: 29));
    expect(attempts, 1);
    await t.pump(const Duration(seconds: 1));
    await result;
    pending.complete(http.Response('{}', 200));
    await t.pump();
    expect(attempts, 1);
  });
  test('Late history cannot replace another conversation', () async {
    final old = Completer<http.Response>();
    final started = Completer<void>();
    final fake = FakeSocialTransport()
      ..enqueueHandler((_) {
        started.complete();
        return old.future;
      })
      ..enqueueData(history('two', 'latest'));
    final c = AssistantController(AssistantRepository(fake.transport));
    addTearDown(c.dispose);
    final first = c.select('a');
    await started.future;
    await c.select('b');
    old.complete(
      http.Response(jsonEncode({'data': history('one', 'old')}), 200),
    );
    await first;
    expect(c.session, 'b');
    expect(c.rows.single['content'], 'latest');
  });

  test('Retry rejects user, pending, missing or foreign message', () async {
    final fake = FakeSocialTransport()
      ..enqueueData({
        'assistantHistory': {
          'edges': [
            {
              'node': {'id': '1', 'role': 'user', 'status': 'FAILED'},
            },
            {
              'node': {'id': '2', 'role': 'assistant', 'status': 'PENDING'},
            },
            {
              'node': {'role': 'assistant', 'status': 'FAILED'},
            },
          ],
        },
      });
    final c = AssistantController(AssistantRepository(fake.transport));
    addTearDown(c.dispose);
    await c.select('s');
    for (final row in [
      ...c.rows,
      {'id': '3', 'role': 'assistant', 'status': 'FAILED'},
    ]) {
      expect(await c.send('', retry: row), isFalse);
    }
    expect(fake.calls, hasLength(1));
  });

  testWidgets(
    'IME, double submit and lost answer do not duplicate a mutation',
    (t) async {
      final fake = FakeSocialTransport();
      const sessions = {
        'assistantSessions': {'edges': <Object>[]},
      };
      fake.enqueueData(sessions);
      fake.enqueueNetworkError();
      fake.enqueueData(sessions);
      await t.pumpWidget(
        MaterialApp(
          home: AssistantScreen(
            repository: AssistantRepository(fake.transport),
          ),
        ),
      );
      await t.pumpAndSettle();
      final field = find.byType(TextField);
      await t.enterText(field, 'Phở');
      final controller = t.widget<TextField>(field).controller!;
      controller.value = const TextEditingValue(
        text: 'Phở',
        composing: TextRange(start: 0, end: 3),
        selection: TextSelection.collapsed(offset: 3),
      );
      await t.tap(find.byTooltip('Gửi câu hỏi'));
      await t.pump();
      expect(fake.calls, hasLength(1));
      await t.enterText(field, 'Phở');
      await t.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
      await t.sendKeyEvent(LogicalKeyboardKey.enter);
      await t.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
      await t.pump();
      expect(fake.calls, hasLength(1));
      await t.sendKeyEvent(LogicalKeyboardKey.enter);
      await t.pumpAndSettle();
      expect(
        fake.calls.where((call) => call.query.contains('askAssistant')),
        hasLength(1),
      );
      expect(controller.text.trim(), 'Phở');
      expect(find.textContaining('Kết nối bị gián đoạn'), findsOneWidget);
    },
  );

  test('Concurrent sends and authentication loss', () async {
    final fake = FakeSocialTransport()..enqueueGraphQLError('UNAUTHENTICATED');
    final c = AssistantController(AssistantRepository(fake.transport));
    addTearDown(c.dispose);
    final result = c.send('Mì');
    expect(await c.send('Mì'), isFalse);
    expect(await result, isFalse);
    expect(c.rows, isEmpty);
    expect(c.error, contains('đăng nhập lại'));
    expect(fake.calls, hasLength(1));
  });

  test('Waiting and empty suggestions are different from API errors', () async {
    final fake = FakeSocialTransport()
      ..enqueueData({
        'trending': {'state': 'WAITING', 'edges': []},
      })
      ..enqueueData({
        'randomDish': {'state': 'EMPTY'},
      })
      ..enqueueData({'randomDish': null})
      ..enqueueGraphQLError('INTEGRATION_UNAVAILABLE');
    final repo = DiscoveryRepository(fake.transport);
    expect((await repo.trends()).waiting, isTrue);
    expect(await repo.random(), isNull);
    expect(await repo.random(), isNull);
    await expectLater(repo.random(), throwsFormatException);
  });

  test(
    'Nearby uses supplied center and limits output to 50 inside 5km',
    () async {
      final fake = FakeSocialTransport()
        ..enqueueData({
          'nearbyPlaces': {
            'usedDefaultLocation': false,
            'places': [
              for (int i = 60; i > 0; i--)
                {'name': 'Quán $i', 'distanceMeters': 100 * i},
            ],
          },
        });
      final data = await DiscoveryRepository(fake.transport)
          .nearby((latitude: 1.0, longitude: 2.0));
      expect(fake.calls.single.variables, {
        'location': {'latitude': 1.0, 'longitude': 2.0},
      });
      expect(data.places, hasLength(50));
      expect(data.places.first.distance, 100);
      expect(data.places.last.distance, 5000);
      expect(data.defaultLocation, isFalse);
    },
  );

  for (final mode in ['granted', 'denied', 'error', 'timeout']) {
    testWidgets('Nearby requests geolocation on explicit click only ($mode)', (
      t,
    ) async {
      int calls = 0;
      final fake = FakeSocialTransport();
      for (final isDefault in [true, mode != 'granted']) {
        fake.enqueueData({
          'nearbyPlaces': {'usedDefaultLocation': isDefault, 'places': []},
        });
      }
      await t.pumpWidget(
        wrap(
          NearbyPanel(
            repository: DiscoveryRepository(fake.transport),
            onSearch: (_) {},
            locate: () async {
              calls++;
              if (mode == 'error') throw Exception();
              if (mode == 'timeout') {
                return Completer<({double latitude, double longitude})?>()
                    .future;
              }
              if (mode == 'denied') return null;
              return (latitude: 1.0, longitude: 2.0);
            },
          ),
        ),
      );
      await t.pumpAndSettle();
      expect(calls, 0);
      expect(fake.calls.first.variables, isEmpty);
      await t.tap(find.text('Dùng vị trí của tôi'));
      if (mode == 'timeout') await t.pump(const Duration(seconds: 10));
      await t.pumpAndSettle();
      if (mode == 'timeout') {
        expect(find.textContaining('Quá thời gian định vị'), findsOneWidget);
      }
      expect(calls, 1);
      expect(
        fake.calls.last.variables.containsKey('location'),
        mode == 'granted',
      );
      expect(
        find.textContaining('quanh vị trí mặc định'),
        mode == 'granted' ? findsNothing : findsOneWidget,
      );
    });
  }

  testWidgets('An older search cannot replace a newer query', (t) async {
    final pending = Completer<http.Response>();
    Map<String, Object> hits(String name) => {
      'search': {
        'edges': [
          {
            'node': {
              'dish': {'name': name},
            },
          },
        ],
      },
    };
    final fake = FakeSocialTransport()
      ..enqueueHandler((_) => pending.future)
      ..enqueueData(hits('Bún bò'));
    await t.pumpWidget(
      MaterialApp(
        home: DiscoverySearchScreen(
          repository: DiscoverySearchRepository(fake.transport),
          initialQuery: 'pho',
        ),
      ),
    );
    await t.pump();
    expect(fake.calls, hasLength(1));
    await t.enterText(find.byType(TextField), 'bun');
    await t.testTextInput.receiveAction(TextInputAction.search);
    await t.pumpAndSettle();
    expect(find.textContaining('Bún bò'), findsOneWidget);
    pending.complete(http.Response(jsonEncode({'data': hits('Pho bo')}), 200));
    await t.pumpAndSettle();
    expect(find.textContaining('Bún bò'), findsOneWidget);
    expect(find.textContaining('Pho bo'), findsNothing);
  });

  for (final width in [360.0, 412.0, 1280.0]) {
    testWidgets('Search filter and layout at $width', (t) async {
      t.view.physicalSize = Size(width, 760);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      final fake = FakeSocialTransport()
        ..enqueueData({
          'search': {'edges': []},
        })
        ..enqueueData({
          'search': {'edges': []},
        });
      await t.pumpWidget(
        MaterialApp(
          home: DiscoverySearchScreen(
            repository: DiscoverySearchRepository(fake.transport),
            initialQuery: 'pho',
          ),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.widgetWithText(ChoiceChip, 'Quán'));
      await t.pumpAndSettle();
      expect(fake.calls.last.variables, {'query': 'pho', 'type': 'RESTAURANT'});
      expect(t.takeException(), isNull);
    });
  }
}

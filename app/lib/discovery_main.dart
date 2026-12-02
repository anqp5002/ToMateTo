import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'core/session/session_store.dart';
import 'core/theme/app_theme.dart';
import 'core/theme/app_tokens.dart';
import 'core/transport/graphql_transport.dart';
import 'features/assistant/assistant_controller.dart';
import 'features/assistant/assistant_repository.dart';
import 'features/assistant/assistant_screen.dart';
import 'features/discovery/device_location.dart';
import 'features/discovery/discovery_api.dart';
import 'features/discovery/discovery_screens.dart';

void main() => runApp(const DiscoveryS10App());

/// Lets the group review its screens while the shared router is being integrated.
final class DiscoveryS10App extends StatefulWidget {
  const DiscoveryS10App({
    this.session,
    this.onLogin,
    this.startCreate,
    this.openRelated,
    this.locate = readDeviceLocation,
    super.key,
  });

  final SessionStore? session;
  final VoidCallback? onLogin;
  final Future<void> Function(AssistantPostDraft draft)? startCreate;
  final ValueChanged<String>? openRelated;
  final LocationReader locate;

  @override
  State<DiscoveryS10App> createState() => _DiscoveryS10AppState();
}

final class _DiscoveryS10AppState extends State<DiscoveryS10App> {
  final http.Client _client = http.Client();
  late final GraphQLTransport _transport = GraphQLTransport(
    endpoint: Uri.parse(
      const String.fromEnvironment('GRAPHQL_URL', defaultValue: '/graphql'),
    ),
    client: _client,
    session: widget.session ?? MemorySessionStore(),
    timeout: const Duration(seconds: 35),
  );
  late final DiscoveryApi _discovery = DiscoveryApi(_transport);

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'ToMateTo',
    theme: buildAppTheme(),
    home: Scaffold(
      appBar: AppBar(title: const Text('Khám phá món ăn')),
      body: Builder(
        builder: (context) => ListView(
          padding: const EdgeInsets.all(AppTokens.space16),
          children: [
            _entry(
              context,
              'Quán gần',
              Icons.place_outlined,
              NearbyPlacesScreen(
                api: _discovery,
                locate: widget.locate,
                openRelated: widget.openRelated,
              ),
            ),
            _entry(
              context,
              'Quay món',
              Icons.casino_outlined,
              RandomDishScreen(
                api: _discovery,
                openRelated: widget.openRelated,
              ),
            ),
            _entry(
              context,
              'Trợ lý món ăn',
              Icons.chat_bubble_outline,
              _AssistantRoute(
                transport: _transport,
                onLogin: widget.onLogin,
                startCreate: widget.startCreate,
              ),
            ),
          ],
        ),
      ),
    ),
  );

  Widget _entry(
    BuildContext context,
    String title,
    IconData icon,
    Widget screen,
  ) => ListTile(
    leading: Icon(icon),
    title: Text(title),
    trailing: const Icon(Icons.chevron_right),
    onTap: () =>
        Navigator.of(context)
            .push<void>(MaterialPageRoute(builder: (_) => screen)),
  );

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }
}

final class _AssistantRoute extends StatefulWidget {
  const _AssistantRoute({
    required this.transport,
    this.onLogin,
    this.startCreate,
  });
  final GraphQLTransport transport;
  final VoidCallback? onLogin;
  final Future<void> Function(AssistantPostDraft draft)? startCreate;

  @override
  State<_AssistantRoute> createState() => _AssistantRouteState();
}

final class _AssistantRouteState extends State<_AssistantRoute> {
  late final _controller = AssistantController(
    AssistantRepository(widget.transport),
  );

  @override
  Widget build(BuildContext context) => AssistantScreen(
    controller: _controller,
    onLogin: widget.onLogin,
    startCreate: widget.startCreate,
  );

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }
}

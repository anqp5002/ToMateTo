import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:http/http.dart' as http;

import 'core/failure/app_failure.dart';
import 'core/navigation/app_router.dart';
import 'core/navigation/navigation_context.dart';
import 'core/session/login_device_id.dart';
import 'core/session/session_store.dart';
import 'core/theme/app_theme.dart';
import 'core/transport/graphql_transport.dart';
import 'features/auth/auth_screen.dart';
import 'features/app_home.dart';
import 'repositories/content_repository.dart';
import 'features/auth/recovery_screen.dart';
import 'features/auth/session_controller.dart';
import 'features/smoke/smoke_controller.dart';
import 'features/smoke/smoke_screen.dart';
import 'features/social/social_repository.dart';
import 'features/taste/taste_events.dart';
import 'features/taste/taste_repository.dart';
import 'features/taste/taste_session_controller.dart';
import 'features/web/web_content.dart';

void main() {
  runApp(const ToMateToApp());
}

final class ToMateToApp extends StatefulWidget {
  const ToMateToApp({super.key});

  @override
  State<ToMateToApp> createState() => _ToMateToAppState();
}

final class _ToMateToAppState extends State<ToMateToApp>
    with WidgetsBindingObserver {
  final http.Client _client = http.Client();
  late final GoRouter _router;
  late final SmokeController? _smoke;
  late final SessionController _session;
  SocialRepository? _socialRepo;
  TasteSessionController? _tasteSession;
  TasteEventTracker? _tasteTracker;
  final _navigation = NavigationContext();

  void _syncTasteAccount() {
    if (!_session.restored) return;
    _tasteSession?.syncAccount(_session.userId);
  }

  void _clearImperativeRoutesAndTaste() {
    _tasteSession?.syncAccount(null);
    _tasteTracker?.reset();
    _router.routerDelegate.navigatorKey.currentState?.popUntil(
      (route) => route.isFirst,
    );
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final taste = _tasteSession;
    if (taste == null) return;
    switch (state) {
      case AppLifecycleState.resumed:
        taste.onAppResumed();
      case AppLifecycleState.inactive:
      case AppLifecycleState.hidden:
      case AppLifecycleState.paused:
      case AppLifecycleState.detached:
        taste.onAppBackgrounded();
    }
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    const String config = String.fromEnvironment('GRAPHQL_URL');
    final endpoint = configuredGraphQLEndpoint(
      config,
      allowLoopbackHttp:
          kDebugMode || (kIsWeb && isLoopbackGraphQLHost(Uri.base.host)),
      allowAndroidEmulatorHttp:
          kDebugMode && defaultTargetPlatform == TargetPlatform.android,
    );
    final AccountSessionStore store = kIsWeb
        ? const SecureAccountSessionStore(
            FlutterSecureStorage(
              webOptions: WebOptions(useSessionStorage: true),
            ),
          )
        : switch (defaultTargetPlatform) {
            TargetPlatform.android || TargetPlatform.iOS =>
              const SecureAccountSessionStore(FlutterSecureStorage()),
            _ => MemorySessionStore(),
          };
    final GraphQLTransport? transport = endpoint != null
        ? GraphQLTransport(
            endpoint: endpoint,
            client: _client,
            session: CallbackSessionStore(() => _session.readToken()),
            onSessionRejected: (token) => _session.handleSessionRejected(token),
          )
        : null;
    final loginDeviceId = LoginDeviceId(const FlutterSecureStorage());
    _session = SessionController(
      transport,
      store,
      readDeviceId: loginDeviceId.read,
    );
    _smoke = kDebugMode && endpoint == null ? SmokeController(null) : null;
    final sessionRestoration = _session.restore();
    final gateway = transport == null || endpoint == null
        ? null
        : GraphQLContentRepository(
            transport: transport,
            client: _client,
            session: _session,
            baseUri: endpoint,
          );
    if (kIsWeb && gateway != null) {
      GoRouter.optionURLReflectsImperativeAPIs = true;
    }
    final GraphQLTransport? assistantTransport = transport == null
        ? null
        : GraphQLTransport(
            endpoint: transport.endpoint,
            client: _client,
            session: CallbackSessionStore(() => _session.readToken()),
            timeout: const Duration(seconds: 30),
            onSessionRejected: (token) => _session.handleSessionRejected(token),
          );
    if (transport != null) {
      _socialRepo = SocialRepository(transport);
      final tasteSession = TasteSessionController(
        gateway: TasteRepository(
          transport,
          adjustTransport: assistantTransport,
        ),
      );
      _tasteSession = tasteSession;
      _tasteTracker = TasteEventTracker(session: tasteSession);
      _session.addListener(_syncTasteAccount);
      sessionRestoration.then((_) {
        if (mounted) _syncTasteAccount();
      });
    }
    _router = buildAppRouter(
      navigation: _navigation,
      redirect: kIsWeb
          ? (_, _) =>
                _session.restored ? null : sessionRestoration.then((_) => null)
          : null,
      webContent: kIsWeb && gateway != null && transport != null
          ? WebContent(
              gateway: gateway,
              transport: transport,
              assistantTransport: assistantTransport,
              session: _session,
              logout: _logout,
            ).routes
          : null,
      home: (context) => ListenableBuilder(
        listenable: _session,
        builder: (context, _) {
          if (transport == null || gateway == null) {
            return _missingEndpointHome(context);
          }
          if (!_session.restored) {
            return const Scaffold(
              body: Center(child: CircularProgressIndicator()),
            );
          }
          return AppHome(
            transport: transport,
            assistantTransport: assistantTransport,
            gateway: gateway,
            session: _session,
            socialRepo: _socialRepo,
            logout: () => _logout(context),
            tasteSession: _tasteSession,
            tasteTracker: _tasteTracker,
          );
        },
      ),
      authPage: (_, state) => AuthScreen(
        key: ValueKey(state.uri.path),
        session: _session,
        navigation: _navigation,
        register: state.uri.path == '/register',
        initialEmail: state.extra is String ? state.extra! as String : '',
        expired: state.extra == true,
        forPostAction: kIsWeb && state.uri.queryParameters['reason'] == 'post',
        returnTarget: kIsWeb
            ? InternalTarget.tryParse(state.uri.queryParameters['returnTo'])
            : null,
      ),
      recoveryPage: (_, state) => RecoveryScreen(
        transport: transport,
        initialEmail: state.extra is String ? state.extra! as String : '',
        loginLocation: kIsWeb
            ? InternalTarget.tryParse(state.uri.queryParameters['returnTo'])
                      ?.authPath('/login') ??
                  '/login'
            : '/login',
      ),
    );
    _session.onExpired = () {
      if (!mounted) return;
      final uri = _router.routeInformationProvider.value.uri;
      final path = kIsWeb ? uri.toString() : uri.path;
      try {
        _navigation.rememberTarget(InternalTarget.parse(path));
      } on FormatException {
        _navigation.clear();
      }
      _smoke?.reset();
      _clearImperativeRoutesAndTaste();
      _router.go(
        kIsWeb ? webLoginLocation(_navigation.back().path) : '/login',
        extra: true,
      );
    };
  }

  Widget _missingEndpointHome(BuildContext context) {
    if (!kDebugMode) {
      return Scaffold(
        appBar: AppBar(title: const Text('ToMateTo')),
        body: const SafeArea(
          child: Center(
            child: Padding(
              padding: EdgeInsets.all(24),
              child: Text(
                'Không thể kết nối với ToMateTo. Vui lòng liên hệ nhóm hỗ trợ.',
                textAlign: TextAlign.center,
              ),
            ),
          ),
        ),
      );
    }
    return Column(
      children: [
        Material(child: SafeArea(child: _accountActions(context))),
        Expanded(child: SmokeScreen(controller: _smoke!)),
      ],
    );
  }

  Widget _accountActions(BuildContext context, {String? target}) {
    if (!_session.restored) return const LinearProgressIndicator();
    final name = _session.displayName;
    if (name == null) {
      return TextButton(
        onPressed: () {
          if (target != null) {
            try {
              _navigation.rememberTarget(InternalTarget.parse(target));
            } on FormatException {
              _navigation.clear();
            }
          }
          context.go('/login');
        },
        child: const Text('Đăng nhập'),
      );
    }
    return Wrap(
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(name),
        TextButton(
          onPressed: _session.busy ? null : () => _logout(context),
          child: const Text('Đăng xuất'),
        ),
      ],
    );
  }

  Future<void> _logout(BuildContext context) async {
    while (context.mounted) {
      final done = await _session.logout();
      if (!context.mounted) return;
      if (done) {
        _navigation.clear();
        _smoke?.reset();
        _clearImperativeRoutesAndTaste();
        context.go('/');
        return;
      }
      final local = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: const Text('Chưa xác nhận đăng xuất trên máy chủ.'),
          content: _session.failure?.kind == FailureKind.serviceUnavailable
              ? const Text(serviceUnavailableMessage)
              : null,
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('Thử lại'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('Kết thúc trên thiết bị'),
            ),
          ],
        ),
      );
      if (!context.mounted || local == null) return;
      if (!local) continue;
      final cleared = await _session.endLocalSession();
      if (!context.mounted) return;
      if (cleared) {
        _navigation.clear();
        _smoke?.reset();
        _clearImperativeRoutesAndTaste();
        context.go('/');
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Chưa thể xóa phiên trên thiết bị.')),
        );
      }
      return;
    }
  }

  @override
  Widget build(BuildContext context) => MaterialApp.router(
    title: 'ToMateTo',
    debugShowCheckedModeBanner: false,
    theme: buildAppTheme(),
    routerConfig: _router,
  );

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _session.removeListener(_syncTasteAccount);
    _tasteSession?.dispose();
    _router.dispose();
    _smoke?.dispose();
    _session.dispose();
    _client.close();
    super.dispose();
  }
}

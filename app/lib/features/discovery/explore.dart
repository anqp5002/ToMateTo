import 'package:flutter/material.dart';

import '../../shared/widgets/brand_header.dart';

import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';
import '../../core/theme/app_tokens.dart';
import '../notifications/notification_screen.dart';
import 'assistant_controller.dart';
import 'assistant_screen.dart';
import 'discovery_panels.dart';
import 'discovery_repository.dart';
import 'search_repository.dart';
import 'search_screen.dart';

enum Section { trends, places, dish, notifications, assistant }

class Explore extends StatelessWidget {
  const Explore({
    super.key,
    required this.transport,
    required this.loggedIn,
    required this.login,
    this.onOpenPost,
    this.onDraft,
    this.assistantTransport,
    this.onSearch,
    this.onRestaurantSearch,
    this.mapBuilder,
    this.notifications,
    this.onOpenNotification,
    this.section,
    this.onOpenSection,
  });
  final GraphQLTransport transport;
  // The shell can supply the same Edge endpoint and session with a longer HTTP deadline.
  final GraphQLTransport? assistantTransport;
  final bool loggedIn;
  final VoidCallback login;
  final ValueChanged<String>? onOpenPost;
  final ValueChanged<JsonMap>? onDraft;

  final ValueChanged<String>? onSearch;
  final ValueChanged<String>? onRestaurantSearch;
  final PlacesMapBuilder? mapBuilder;
  final NotificationController? notifications;
  final OpenNotification? onOpenNotification;
  final Section? section;
  final ValueChanged<Section>? onOpenSection;

  Widget _page(BuildContext context, Section mode, String title) {
    final repository = DiscoveryRepository(transport);
    void search(String query) {
      // POST indexes dishes and captions. Venue names belong to RESTAURANT.
      final places = mode == Section.places;
      final open = places ? onRestaurantSearch : onSearch;
      if (open != null) {
        open(query);
        return;
      }
      Navigator.of(context).push(
        MaterialPageRoute<void>(
          builder: (_) => DiscoverySearchScreen(
            repository: DiscoverySearchRepository(transport),
            initialQuery: query,
            initialType: places ? 'RESTAURANT' : null,
            postsOnly: !places,
            onOpenPost: onOpenPost,
          ),
        ),
      );
    }

    if (mode == Section.assistant) {
      return AssistantScreen(
        repository: AssistantRepository(transport, writes: assistantTransport),
        onDraft: onDraft,
      );
    }
    if (mode == Section.notifications) {
      return NotificationScreen(
        api: transport,
        controller: notifications,
        onOpen: onOpenNotification,
      );
    }
    return Scaffold(
      appBar: BrandHeader.forScreen(context, title: title),
      body: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 760),
          child: ListView(
            padding: const EdgeInsets.all(20),
            children: [
              if (BrandHomeAction.scope(context) != null) ...[
                Text(title, style: Theme.of(context).textTheme.headlineSmall),
                const SizedBox(height: 16),
              ],
              if (mode == Section.trends)
                TrendingPanel(repository: repository, onDish: search),
              if (mode == Section.dish)
                RandomDishPanel(repository: repository, onDish: search),
              if (mode == Section.places)
                NearbyPanel(
                  repository: repository,
                  onSearch: search,
                  mapBuilder: mapBuilder,
                ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final current = section;
    if (current != null) {
      return _page(context, current, switch (current) {
        Section.trends => 'Xu hướng',
        Section.places => 'Quán gần đây',
        Section.dish => 'Hôm nay ăn gì?',
        Section.assistant => 'Trợ lý món ăn',
        Section.notifications => 'Thông báo',
      });
    }
    Widget tile(
      Section mode,
      String title,
      String hint,
      IconData icon, {
      bool account = false,
    }) {
      final locked = account && !loggedIn;
      return Card(
        clipBehavior: Clip.antiAlias,
        child: ListTile(
          contentPadding: const EdgeInsets.symmetric(
            horizontal: 20,
            vertical: 10,
          ),
          leading: Icon(icon, color: Theme.of(context).colorScheme.primary),
          title: Text(title),
          subtitle: Text(locked ? 'Đăng nhập để tiếp tục' : hint),
          trailing: Icon(locked ? Icons.lock_outline : Icons.chevron_right),
          onTap: () => onOpenSection != null
              ? onOpenSection!(mode)
              : locked
              ? login()
              : Navigator.of(context).push(
                  MaterialPageRoute<void>(
                    builder: (context) => _page(context, mode, title),
                  ),
                ),
        ),
      );
    }

    return Scaffold(
      appBar: BrandHeader.forScreen(context, title: 'Khám phá'),
      body: LayoutBuilder(
        builder: (context, box) {
          final wide = box.maxWidth >= 850;
          final width = wide ? 380.0 : box.maxWidth;
          return SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(
                  maxWidth: AppTokens.maxContentWidth,
                ),
                child: Wrap(
                  alignment: WrapAlignment.center,
                  spacing: 12,
                  runSpacing: 8,
                  children: [
                    for (final entry in [
                      tile(
                        Section.trends,
                        'Xu hướng',
                        'Các món đang được quan tâm',
                        Icons.trending_up,
                      ),
                      tile(
                        Section.places,
                        'Quán gần đây',
                        'Tìm trong bán kính 5 km',
                        Icons.place_outlined,
                      ),
                      tile(
                        Section.dish,
                        'Hôm nay ăn gì?',
                        'Quay ngẫu nhiên một món',
                        Icons.casino_outlined,
                      ),
                      tile(
                        Section.assistant,
                        'Trợ lý món ăn',
                        'Hỏi và xem lại hội thoại',
                        Icons.chat_outlined,
                        account: true,
                      ),
                      if (BrandHomeAction.scope(context) == null)
                        tile(
                          Section.notifications,
                          'Thông báo',
                          'Kiểm tra số thông báo chưa đọc',
                          Icons.notifications_outlined,
                          account: true,
                        ),
                    ])
                      SizedBox(width: width, child: entry),
                  ],
                ),
              ),
            ),
          );
        },
      ),
    );
  }
}

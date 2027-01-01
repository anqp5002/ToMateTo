import '../../shared/widgets/brand_header.dart';

import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/editorial_motion.dart';
import '../notifications/notification_screen.dart';
import '../taste/taste_events.dart';
import '../taste/taste_session_controller.dart';
import 'assistant_controller.dart';
import 'assistant_screen.dart';
import 'browser_position.dart';
import 'discovery_panels.dart';
import 'discovery_repository.dart';
import 'position_android.dart';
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
    this.tasteSession,
    this.tasteTracker,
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
  final TasteSessionController? tasteSession;
  final TasteEventTracker? tasteTracker;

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
            tasteSession: tasteSession,
            tasteTracker: tasteTracker,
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
      backgroundColor: AppTokens.canvas,
      appBar: BrandHeader.forScreen(context, title: title),
      body: LayoutBuilder(
        builder: (context, box) {
          final double side = math.max(
            AppTokens.space24,
            (box.maxWidth - 772) / 2,
          );
          return ListView(
            padding: EdgeInsets.symmetric(
              horizontal: side,
              vertical: AppTokens.space24,
            ),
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
                  locate:
                      !kIsWeb && defaultTargetPlatform == TargetPlatform.android
                      ? requestAndroidPosition
                      : requestPosition,
                  onSearch: search,
                  onOpenPost: onOpenPost,
                  tasteSession: tasteSession,
                  tasteTracker: tasteTracker,
                  mapBuilder: mapBuilder,
                ),
            ],
          );
        },
      ),
    );
  }

  void _open(BuildContext context, Section mode, String title, bool locked) {
    if (onOpenSection != null) {
      onOpenSection!(mode);
      return;
    }
    if (locked) {
      login();
      return;
    }
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (context) => _page(context, mode, title),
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

    Widget bentoCard({
      required Section mode,
      required String title,
      required String hint,
      required IconData icon,
      required List<String> previewTags,
      bool account = false,
      bool featured = false,
      int index = 0,
    }) {
      final bool locked = account && !loggedIn;
      return EditorialEntrance(
        index: index,
        child: EditorialHoverSurface(
          baseColor: featured ? AppTokens.brandSoft : AppTokens.surface,
          hoverColor: featured
              ? const Color(0xFFF4DFD8)
              : const Color(0xFFFAF5EE),
          borderColor: featured
              ? AppTokens.brand.withValues(alpha: 0.24)
              : AppTokens.border,
          hoverBorderColor: featured ? AppTokens.brand : AppTokens.borderStrong,
          onTap: () => _open(context, mode, title, locked),
          builder: (context, hovered) => Padding(
            padding: EdgeInsets.all(
              featured ? AppTokens.space24 : AppTokens.space16,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Row(
                  children: <Widget>[
                    Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: featured
                            ? AppTokens.brand
                            : AppTokens.canvasWarm,
                        borderRadius: BorderRadius.circular(
                          AppTokens.innerRadius,
                        ),
                      ),
                      child: Icon(
                        icon,
                        size: 20,
                        color: featured ? AppTokens.surface : AppTokens.ink,
                      ),
                    ),
                    const Spacer(),
                    if (locked)
                      const Icon(
                        Icons.lock_outline_rounded,
                        size: 18,
                        color: AppTokens.muted,
                      )
                    else
                      SlidingArrowCue(
                        hovered: hovered,
                        icon: Icons.arrow_forward_rounded,
                        color: featured
                            ? AppTokens.brand
                            : (hovered ? AppTokens.brand : AppTokens.muted),
                      ),
                  ],
                ),
                SizedBox(
                  height: featured ? AppTokens.space16 : AppTokens.space12,
                ),
                Text(
                  title,
                  style: TextStyle(
                    fontFamily: AppTokens.headingFont,
                    fontSize: featured ? 24 : 19,
                    fontWeight: FontWeight.w700,
                    letterSpacing: -0.3,
                    color: AppTokens.ink,
                  ),
                ),
                const SizedBox(height: AppTokens.space4),
                Text(
                  locked ? 'Đăng nhập để tiếp tục' : hint,
                  style: const TextStyle(
                    fontSize: 14,
                    height: 1.45,
                    color: AppTokens.muted,
                  ),
                ),
                if (previewTags.isNotEmpty) ...<Widget>[
                  const SizedBox(height: AppTokens.space12),
                  Wrap(
                    spacing: AppTokens.space8,
                    runSpacing: AppTokens.space8,
                    children: <Widget>[
                      for (final String tag in previewTags)
                        AppChip(tag, accent: featured),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ),
      );
    }

    final Widget assistantCard = bentoCard(
      mode: Section.assistant,
      title: 'Trợ lý món ăn',
      hint: 'Hỏi gợi ý theo khẩu vị, xem lại hội thoại và tạo bản nháp bài',
      icon: Icons.chat_bubble_outline_rounded,
      previewTags: const <String>['Gợi ý bữa tối', 'Tạo bản nháp', 'Lịch sử'],
      account: true,
      featured: true,
      index: 0,
    );
    final Widget trendsCard = bentoCard(
      mode: Section.trends,
      title: 'Xu hướng',
      hint: 'Các món đang được quan tâm trong 7 ngày',
      icon: Icons.trending_up_rounded,
      previewTags: const <String>['Top tuần này', 'Món nổi bật'],
      index: 1,
    );
    final Widget dishCard = bentoCard(
      mode: Section.dish,
      title: 'Hôm nay ăn gì?',
      hint: 'Quay ngẫu nhiên một món khi chưa biết chọn gì',
      icon: Icons.casino_outlined,
      previewTags: const <String>['Gợi ý nhanh', 'Mở bài liên quan'],
      index: 2,
    );
    final Widget placesCard = bentoCard(
      mode: Section.places,
      title: 'Quán gần đây',
      hint: 'Tìm quán ăn trên bản đồ trong bán kính 5 km',
      icon: Icons.place_outlined,
      previewTags: const <String>['Bán kính 5 km', 'Bản đồ quán'],
      index: 3,
    );
    final Widget notificationsCard = bentoCard(
      mode: Section.notifications,
      title: 'Thông báo',
      hint: 'Kiểm tra số thông báo chưa đọc và tương tác mới',
      icon: Icons.notifications_outlined,
      previewTags: const <String>['Chưa đọc', 'Cập nhật mới'],
      account: true,
      index: 4,
    );

    return Scaffold(
      backgroundColor: AppTokens.canvas,
      appBar: BrandHeader.forScreen(context, title: 'Khám phá'),
      body: LayoutBuilder(
        builder: (context, box) {
          final bool wide = box.maxWidth >= 680;
          return SingleChildScrollView(
            padding: EdgeInsets.symmetric(
              horizontal: wide ? AppTokens.space24 : AppTokens.space16,
              vertical: AppTokens.space16,
            ),
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 1040),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    Text(
                      'Chọn món và địa điểm phù hợp',
                      style: TextStyle(
                        fontFamily: AppTokens.headingFont,
                        fontSize: wide ? 26 : 24,
                        fontWeight: FontWeight.w700,
                        letterSpacing: -0.4,
                        color: AppTokens.ink,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space4),
                    const Text(
                      'Theo dõi xu hướng 7 ngày, tìm quán trong 5 km hoặc nhờ trợ lý gợi ý.',
                      style: TextStyle(fontSize: 14, color: AppTokens.muted),
                    ),
                    const SizedBox(height: AppTokens.space16),
                    if (wide) ...<Widget>[
                      IntrinsicHeight(
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: <Widget>[
                            Expanded(flex: 7, child: assistantCard),
                            const SizedBox(width: AppTokens.space12),
                            Expanded(flex: 5, child: placesCard),
                          ],
                        ),
                      ),
                      const SizedBox(height: AppTokens.space12),
                      IntrinsicHeight(
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: <Widget>[
                            Expanded(child: trendsCard),
                            const SizedBox(width: AppTokens.space12),
                            Expanded(child: dishCard),
                            if (BrandHomeAction.scope(context) == null) ...[
                              const SizedBox(width: AppTokens.space12),
                              Expanded(child: notificationsCard),
                            ],
                          ],
                        ),
                      ),
                    ] else ...<Widget>[
                      assistantCard,
                      const SizedBox(height: AppTokens.space12),
                      trendsCard,
                      const SizedBox(height: AppTokens.space12),
                      placesCard,
                      const SizedBox(height: AppTokens.space12),
                      dishCard,
                      if (BrandHomeAction.scope(context) == null) ...[
                        const SizedBox(height: AppTokens.space12),
                        notificationsCard,
                      ],
                    ],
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

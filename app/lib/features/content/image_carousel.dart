import 'dart:ui';

import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import 'content_tokens.dart';

final class ImageCarousel extends StatefulWidget {
  const ImageCarousel({
    super.key,
    required this.urls,
    this.height = 144,
    this.borderRadius = AppTokens.controlRadius,
    this.fallbackIndex = 0,
  });

  final List<String> urls;
  final double? height;
  final double borderRadius;
  final int fallbackIndex;

  @override
  State<ImageCarousel> createState() => _ImageCarouselState();
}

final class _ImageCarouselState extends State<ImageCarousel> {
  late final PageController _controller;
  int _currentPage = 0;

  @override
  void initState() {
    super.initState();
    _controller = PageController();
  }

  @override
  void didUpdateWidget(covariant ImageCarousel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_currentPage >= widget.urls.length && widget.urls.isNotEmpty) {
      _currentPage = 0;
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  static const double _defaultHeight = 144;
  static const double _thumbSize = 56;

  void _goToPage(int index) {
    if (index < 0 || index >= widget.urls.length) {
      return;
    }
    if (_controller.hasClients) {
      _controller.animateToPage(
        index,
        duration: const Duration(milliseconds: 220),
        curve: Curves.easeOut,
      );
    } else {
      setState(() {
        _currentPage = index;
      });
    }
  }

  Widget _buildMedia(List<String> urls) {
    final Widget pageContent = urls.isEmpty
        ? _FallbackImage(fallbackIndex: widget.fallbackIndex)
        : ScrollConfiguration(
            behavior: ScrollConfiguration.of(context).copyWith(
              dragDevices: const <PointerDeviceKind>{
                PointerDeviceKind.touch,
                PointerDeviceKind.mouse,
                PointerDeviceKind.trackpad,
                PointerDeviceKind.stylus,
              },
            ),
            child: PageView.builder(
              controller: _controller,
              itemCount: urls.length,
              onPageChanged: (int index) {
                setState(() {
                  _currentPage = index;
                });
              },
              itemBuilder: (BuildContext context, int index) {
                return Image.network(
                  urls[index],
                  fit: BoxFit.cover,
                  errorBuilder:
                      (
                        BuildContext context,
                        Object error,
                        StackTrace? stackTrace,
                      ) {
                        return _FallbackImage(
                          fallbackIndex: widget.fallbackIndex + index,
                        );
                      },
                );
              },
            ),
          );

    final Widget media = urls.length <= 1
        ? pageContent
        : Stack(
            fit: StackFit.expand,
            children: <Widget>[
              pageContent,
              Positioned(
                top: AppTokens.space8,
                right: AppTokens.space8,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: AppTokens.ink.withValues(alpha: 0.65),
                    borderRadius: BorderRadius.circular(AppTokens.chipRadius),
                  ),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppTokens.space8,
                      vertical: AppTokens.space4,
                    ),
                    child: Text(
                      '${_currentPage + 1}/${urls.length}',
                      style: const TextStyle(
                        color: AppTokens.surface,
                        fontSize: AppTokens.label,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ),
              ),
              if (_currentPage > 0)
                Positioned(
                  left: AppTokens.space8,
                  top: 0,
                  bottom: 0,
                  child: Center(
                    child: _NavArrowButton(
                      icon: Icons.chevron_left,
                      tooltip: 'Ảnh trước',
                      onPressed: () => _goToPage(_currentPage - 1),
                    ),
                  ),
                ),
              if (_currentPage < urls.length - 1)
                Positioned(
                  right: AppTokens.space8,
                  top: 0,
                  bottom: 0,
                  child: Center(
                    child: _NavArrowButton(
                      icon: Icons.chevron_right,
                      tooltip: 'Ảnh tiếp theo',
                      onPressed: () => _goToPage(_currentPage + 1),
                    ),
                  ),
                ),
            ],
          );

    if (widget.borderRadius <= 0) {
      return media;
    }
    return ClipRRect(
      borderRadius: BorderRadius.circular(widget.borderRadius),
      child: media,
    );
  }

  List<Widget> _buildDots(int count) {
    return <Widget>[
      const SizedBox(height: AppTokens.space8),
      Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: List<Widget>.generate(count, (int index) {
          final bool isActive = index == _currentPage;
          return GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () => _goToPage(index),
            child: Padding(
              padding: const EdgeInsets.all(AppTokens.space4),
              child: Container(
                width: AppTokens.space8,
                height: AppTokens.space8,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: isActive ? AppTokens.brand : AppTokens.border,
                ),
              ),
            ),
          );
        }),
      ),
    ];
  }

  List<Widget> _buildThumbnails(List<String> urls) {
    return <Widget>[
      const SizedBox(height: AppTokens.space8),
      SizedBox(
        height: _thumbSize,
        child: ListView.separated(
          scrollDirection: Axis.horizontal,
          itemCount: urls.length,
          separatorBuilder: (_, _) => const SizedBox(width: AppTokens.space8),
          itemBuilder: (BuildContext context, int index) {
            final bool isActive = index == _currentPage;
            return GestureDetector(
              onTap: () => _goToPage(index),
              child: Container(
                width: _thumbSize,
                height: _thumbSize,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                  border: Border.all(
                    color: isActive ? AppTokens.brand : AppTokens.border,
                    width: isActive ? 2 : 1,
                  ),
                ),
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(
                    AppTokens.controlRadius - 1,
                  ),
                  child: Image.network(
                    urls[index],
                    fit: BoxFit.cover,
                    errorBuilder: (_, _, _) => _FallbackImage(
                      fallbackIndex: widget.fallbackIndex + index,
                    ),
                  ),
                ),
              ),
            );
          },
        ),
      ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final List<String> urls = widget.urls;
    final double? height = widget.height;

    if (height == null) {
      return LayoutBuilder(
        builder: (BuildContext context, BoxConstraints constraints) {
          final Widget media = _buildMedia(urls);
          if (constraints.hasBoundedHeight) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Expanded(child: media),
                if (urls.length > 1) ..._buildDots(urls.length),
              ],
            );
          }
          return Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              SizedBox(
                height: _defaultHeight,
                width: double.infinity,
                child: media,
              ),
              if (urls.length > 1) ..._buildDots(urls.length),
            ],
          );
        },
      );
    }

    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        SizedBox(
          height: height,
          width: double.infinity,
          child: _buildMedia(urls),
        ),
        if (urls.length > 1) ..._buildDots(urls.length),
        if (urls.length > 1) ..._buildThumbnails(urls),
      ],
    );
  }
}

final class _NavArrowButton extends StatelessWidget {
  const _NavArrowButton({
    required this.icon,
    required this.tooltip,
    required this.onPressed,
  });

  final IconData icon;
  final String tooltip;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tooltip,
      child: Material(
        color: AppTokens.ink.withValues(alpha: 0.6),
        shape: const CircleBorder(),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onPressed,
          child: Padding(
            padding: const EdgeInsets.all(AppTokens.space4),
            child: Icon(icon, color: AppTokens.surface, size: 24),
          ),
        ),
      ),
    );
  }
}

final class _FallbackImage extends StatelessWidget {
  const _FallbackImage({required this.fallbackIndex});

  final int fallbackIndex;

  static const double _emojiSize = 40.0;

  @override
  Widget build(BuildContext context) {
    final List<Color> colors = fallbackIndex.isEven
        ? ContentTokens.imageWarm
        : ContentTokens.imageGold;
    return DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: colors,
        ),
      ),
      child: const Center(
        child: Text('🍜', style: TextStyle(fontSize: _emojiSize)),
      ),
    );
  }
}

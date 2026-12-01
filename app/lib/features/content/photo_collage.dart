import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import 'content_tokens.dart';
import 'image_carousel.dart';

final class PhotoCollage extends StatelessWidget {
  const PhotoCollage({
    super.key,
    required this.urls,
    this.onTap,
    this.fallbackIndex = 0,
    this.gap = 2,
  });

  final List<String> urls;
  final VoidCallback? onTap;
  final int fallbackIndex;
  final double gap;

  static const double _aspectRatio = 4 / 3;

  Widget _buildContent() {
    if (urls.isEmpty) {
      return ImageCarousel(
        urls: const <String>[],
        height: null,
        fallbackIndex: fallbackIndex,
        borderRadius: 0,
      );
    }
    if (urls.length == 1) {
      return _CollageTile(url: urls[0]);
    }
    if (urls.length == 2) {
      return Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Expanded(child: _CollageTile(url: urls[0])),
          SizedBox(width: gap),
          Expanded(child: _CollageTile(url: urls[1])),
        ],
      );
    }
    if (urls.length == 3) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Expanded(flex: 3, child: _CollageTile(url: urls[0])),
          SizedBox(height: gap),
          Expanded(
            flex: 2,
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Expanded(child: _CollageTile(url: urls[1])),
                SizedBox(width: gap),
                Expanded(child: _CollageTile(url: urls[2])),
              ],
            ),
          ),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Expanded(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Expanded(child: _CollageTile(url: urls[0])),
              SizedBox(width: gap),
              Expanded(child: _CollageTile(url: urls[1])),
            ],
          ),
        ),
        SizedBox(height: gap),
        Expanded(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Expanded(child: _CollageTile(url: urls[2])),
              SizedBox(width: gap),
              Expanded(
                child: _CollageTile(
                  url: urls[3],
                  extraCount: urls.length > 4 ? urls.length - 4 : 0,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: AspectRatio(aspectRatio: _aspectRatio, child: _buildContent()),
    );
  }
}

final class _CollageTile extends StatelessWidget {
  const _CollageTile({required this.url, this.extraCount = 0});

  final String url;
  final int extraCount;

  @override
  Widget build(BuildContext context) {
    final Widget image = Image.network(
      url,
      fit: BoxFit.cover,
      width: double.infinity,
      height: double.infinity,
      loadingBuilder:
          (
            BuildContext context,
            Widget child,
            ImageChunkEvent? loadingProgress,
          ) {
            if (loadingProgress == null) {
              return child;
            }
            return const ColoredBox(color: ContentTokens.chipBackground);
          },
      errorBuilder:
          (BuildContext context, Object error, StackTrace? stackTrace) {
            return const ColoredBox(
              color: ContentTokens.chipBackground,
              child: Center(
                child: Icon(
                  Icons.broken_image_outlined,
                  color: AppTokens.muted,
                  size: AppTokens.titleMobile,
                ),
              ),
            );
          },
    );

    if (extraCount <= 0) {
      return image;
    }

    return Stack(
      fit: StackFit.expand,
      children: <Widget>[
        image,
        ColoredBox(
          color: AppTokens.ink.withValues(alpha: 0.55),
          child: Center(
            child: Text(
              '+$extraCount',
              style: const TextStyle(
                fontSize: AppTokens.titleMobile,
                fontWeight: FontWeight.w700,
                color: AppTokens.surface,
              ),
            ),
          ),
        ),
      ],
    );
  }
}

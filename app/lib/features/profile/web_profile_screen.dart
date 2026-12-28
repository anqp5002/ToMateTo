import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/failure/app_failure.dart';
import '../../core/theme/app_tokens.dart';
import '../social/social_controls.dart';
import 'profile_controller.dart';
import 'profile_repository.dart';

class WebProfileScreen extends StatefulWidget {
  const WebProfileScreen({
    super.key,
    required this.controller,
    required this.viewerId,
    required this.sessionName,
    required this.imageUri,
    required this.onOpenPost,
    required this.onCreate,
    required this.onEdit,
    required this.onCollections,
    required this.onLogin,
  });

  final ProfileController controller;
  final String? viewerId, sessionName;
  final Uri Function(String) imageUri;
  final ValueChanged<String> onOpenPost;
  final VoidCallback onCreate, onEdit, onCollections, onLogin;

  @override
  State<WebProfileScreen> createState() => _WebProfileScreenState();
}

class _WebProfileScreenState extends State<WebProfileScreen> {
  late final follow = FollowController(widget.controller.userId, null);
  bool get own => widget.viewerId == widget.controller.userId;

  @override
  void initState() {
    super.initState();
    widget.controller.load();
  }

  @override
  void dispose() {
    follow.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(own ? 'Hồ sơ của tôi' : 'Hồ sơ')),
    body: ListenableBuilder(
      listenable: widget.controller,
      builder: (context, _) {
        final model = widget.controller;
        final profile = model.profile;
        final available = profile != null;
        final notAvailable = [
          FailureKind.notFound,
          FailureKind.notAvailable,
          FailureKind.forbidden,
        ].contains(model.failure?.kind);
        bool shown(String field) =>
            own || (profile?.visibleFields.contains(field) ?? false);
        final name = shown('displayName')
            ? profile?.displayName ?? (own ? widget.sessionName : null)
            : null;
        final avatar = shown('avatarUrl') ? profile?.avatarUrl : null;
        return _ProfileColumn(
          key: const PageStorageKey('profile-web'),
          children: [
            Material(
              color: AppTokens.surface,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                side: const BorderSide(color: AppTokens.border),
              ),
              clipBehavior: Clip.antiAlias,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Container(
                    height: 104,
                    decoration: const BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                        colors: <Color>[
                          AppTokens.imageWarmStart,
                          AppTokens.imageWarmEnd,
                        ],
                      ),
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(
                      AppTokens.space24,
                      AppTokens.space16,
                      AppTokens.space24,
                      AppTokens.space24,
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 12,
                      children: [
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.center,
                          children: [
                            _ProfileAvatar(
                              name: name,
                              url: avatar == null || avatar.isEmpty
                                  ? null
                                  : widget.imageUri(avatar),
                            ),
                            const SizedBox(width: 16),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    name?.trim().isNotEmpty == true
                                        ? name!
                                        : own
                                        ? 'Hồ sơ của tôi'
                                        : 'Hồ sơ người dùng',
                                    style: Theme.of(context)
                                        .textTheme
                                        .headlineMedium,
                                  ),
                                  if (shown('bio') &&
                                      profile?.bio?.trim().isNotEmpty == true)
                                    Padding(
                                      padding: const EdgeInsets.only(top: 4),
                                      child: Text(
                                        profile!.bio!,
                                        style: const TextStyle(
                                          color: AppTokens.muted,
                                        ),
                                      ),
                                    ),
                                ],
                              ),
                            ),
                          ],
                        ),
                        if (model.loading) const LinearProgressIndicator(),
                        if (model.failure != null)
                          _ProfileMessage(
                            message: notAvailable
                                ? 'Hồ sơ này không khả dụng.'
                                : own
                                ? 'Chưa tải được thông tin hồ sơ. Tên hiển thị lấy từ phiên đăng nhập.'
                                : 'Chưa tải được thông tin công khai của hồ sơ.',
                            retry: notAvailable ? null : model.load,
                          ),
                        if (available)
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppTokens.space8,
                              vertical: AppTokens.space12,
                            ),
                            decoration: BoxDecoration(
                              color: AppTokens.canvas,
                              borderRadius: BorderRadius.circular(
                                AppTokens.controlRadius,
                              ),
                              border: Border.all(color: AppTokens.border),
                            ),
                            child: IntrinsicHeight(
                              child: Row(
                                children: [
                                  if (profile.postCount != null)
                                    Expanded(
                                      child: _ProfileStatCell(
                                        count: profile.postCount!,
                                        label: 'bài viết',
                                      ),
                                    ),
                                  if (profile.postCount != null &&
                                      profile.followerCount != null)
                                    const VerticalDivider(
                                      width: 1,
                                      color: AppTokens.border,
                                    ),
                                  if (profile.followerCount != null)
                                    Expanded(
                                      child: _ProfileStatCell(
                                        count: profile.followerCount!,
                                        label: 'người theo dõi',
                                      ),
                                    ),
                                  if (profile.followerCount != null &&
                                      profile.followingCount != null)
                                    const VerticalDivider(
                                      width: 1,
                                      color: AppTokens.border,
                                    ),
                                  if (profile.followingCount != null)
                                    Expanded(
                                      child: _ProfileStatCell(
                                        count: profile.followingCount!,
                                        label: 'đang theo dõi',
                                      ),
                                    ),
                                ],
                              ),
                            ),
                          ),
                        if (own)
                          Wrap(
                            spacing: 12,
                            runSpacing: 8,
                            children: [
                              FilledButton(
                                onPressed: widget.onEdit,
                                child: const Text('Sửa hồ sơ'),
                              ),
                              OutlinedButton(
                                onPressed: widget.onCollections,
                                child: const Text('Bộ sưu tập'),
                              ),
                            ],
                          )
                        else if (available) ...[
                          Align(
                            alignment: Alignment.centerLeft,
                            child: FollowButton(
                              controller: follow,
                              viewerId: widget.viewerId,
                              onAuthRequired: widget.onLogin,
                            ),
                          ),
                          if (widget.viewerId != null)
                            const Text('Theo dõi đang chờ API trên máy chủ.'),
                        ],
                      ],
                    ),
                  ),
                ],
              ),
            ),
            if (own || available)
              _ProfileSection(
                title: 'Bài viết',
                children: [
                  if (model.loading ||
                      (model.loadingMore && model.posts.isEmpty))
                    const LinearProgressIndicator()
                  else if (model.posts.isEmpty &&
                      model.postsFailure == null) ...[
                    Text(own ? 'Bạn chưa đăng bài nào' : 'Chưa có bài viết'),
                    if (own)
                      Align(
                        alignment: Alignment.centerLeft,
                        child: FilledButton.tonal(
                          onPressed: widget.onCreate,
                          child: const Text('Tạo bài'),
                        ),
                      ),
                  ],
                  if (model.posts.isNotEmpty)
                    LayoutBuilder(
                      builder: (context, box) {
                        final bool twoCols = box.maxWidth >= 560;
                        if (twoCols) {
                          final double itemWidth = (box.maxWidth - 14) / 2;
                          return Wrap(
                            spacing: 14,
                            runSpacing: 14,
                            children: [
                              for (final post in model.posts)
                                SizedBox(
                                  width: itemWidth,
                                  child: _ProfilePostPhotoCard(
                                    key: ValueKey(post.id),
                                    post: post,
                                    imageUri: widget.imageUri,
                                    onTap: () => widget.onOpenPost(post.id),
                                  ),
                                ),
                            ],
                          );
                        }
                        return Column(
                          children: [
                            for (final (idx, post) in model.posts.indexed) ...[
                              if (idx > 0)
                                const Divider(
                                  height: 1,
                                  color: AppTokens.border,
                                ),
                              ListTile(
                                key: ValueKey(post.id),
                                contentPadding: const EdgeInsets.symmetric(
                                  vertical: AppTokens.space4,
                                ),
                                leading: _ProfilePostThumb(
                                  imageUrl: post.imageUrl,
                                  imageUri: widget.imageUri,
                                ),
                                title: Text(
                                  post.title ?? post.caption ?? 'Bài viết',
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w600,
                                    color: AppTokens.ink,
                                  ),
                                ),
                                subtitle: Text(
                                  '${post.likeCount} lượt thích',
                                  style: const TextStyle(
                                    fontSize: AppTokens.label,
                                    color: AppTokens.muted,
                                  ),
                                ),
                                trailing: const Icon(
                                  Icons.chevron_right_rounded,
                                  color: AppTokens.muted,
                                ),
                                onTap: () => widget.onOpenPost(post.id),
                              ),
                            ],
                          ],
                        );
                      },
                    ),
                  if (model.postsFailure != null)
                    _ProfileMessage(
                      message: 'Chưa tải được bài viết.',
                      retry: () => model.loadMore(first: model.posts.isEmpty),
                    )
                  else if (model.hasMore)
                    OutlinedButton(
                      onPressed: model.loadingMore ? null : model.loadMore,
                      child: Text(
                        model.loadingMore ? 'Đang tải…' : 'Xem thêm bài viết',
                      ),
                    ),
                ],
              ),
          ],
        );
      },
    ),
  );
}

class WebProfileEditor extends StatefulWidget {
  const WebProfileEditor({
    super.key,
    required this.load,
    required this.sessionName,
    required this.imageUri,
    required this.onBack,
  });

  final Future<Profile?> Function() load;
  final String? sessionName;
  final Uri Function(String) imageUri;
  final VoidCallback onBack;

  @override
  State<WebProfileEditor> createState() => WebProfileEditorState();
}

class WebProfileEditorState extends State<WebProfileEditor> {
  late final _name = TextEditingController(text: widget.sessionName ?? '');
  final _bio = TextEditingController();
  bool _loading = true, _picking = false;
  String? _avatar, _imageError;
  Uint8List? _preview;
  Set<String>? _initialFields;
  final _changes = <String, bool>{};
  String _initialName = '', _initialBio = '';
  Future<bool>? _exit;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final profile = await widget.load();
    if (!mounted) return;
    setState(() {
      _loading = false;
      _name.text = _initialName =
          profile?.displayName ?? widget.sessionName ?? '';
      _bio.text = _initialBio = profile?.bio ?? '';
      _avatar = profile?.avatarUrl;
      _initialFields = profile?.visibleFields.toSet();
    });
  }

  Future<bool> confirmExit() {
    if (_loading) return Future.value(true);
    if (_name.text == _initialName &&
        _bio.text == _initialBio &&
        _preview == null &&
        _changes.isEmpty &&
        !_picking) {
      return Future.value(true);
    }
    return _exit ??= showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Bỏ thay đổi?'),
        content: const Text('Nội dung đang chỉnh sẽ bị bỏ khi bạn rời trang.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialog, false),
            child: const Text('Tiếp tục chỉnh'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialog, true),
            child: const Text('Bỏ thay đổi'),
          ),
        ],
      ),
    ).then((answer) => answer == true).whenComplete(() => _exit = null);
  }

  Future<void> _pickAvatar() async {
    setState(() {
      _picking = true;
      _imageError = null;
    });
    try {
      final image = await ImagePicker().pickImage(source: ImageSource.gallery);
      if (!mounted || image == null) return;
      final name = image.name.toLowerCase();
      if (!const ['.jpeg', '.jpg', '.png', '.webp'].any(name.endsWith)) {
        setState(() => _imageError = 'Vui lòng chọn ảnh JPG, PNG hoặc WebP.');
        return;
      }
      if (await image.length() > 10 * 1024 * 1024) {
        if (mounted) setState(() => _imageError = 'Ảnh vượt quá 10 MB.');
        return;
      }
      final bytes = await image.readAsBytes();
      if (mounted) setState(() => _preview = bytes);
    } on Exception {
      if (mounted) {
        setState(() => _imageError = 'Chưa mở được ảnh. Vui lòng chọn lại.');
      }
    } finally {
      if (mounted) setState(() => _picking = false);
    }
  }

  Widget _visibility(String field, String label) {
    final original = _initialFields?.contains(field);
    final selected = _changes[field] ?? original;
    return CheckboxListTile(
      contentPadding: EdgeInsets.zero,
      value: selected,
      tristate: true,
      title: Text(label),
      subtitle: Text(switch (selected) {
        true => 'Công khai',
        false => 'Riêng tư',
        null => 'Chưa tải được thiết lập hiện tại',
      }),
      onChanged: (_) {
        final next = selected != true;
        setState(() {
          if (next == original) {
            _changes.remove(field);
          } else {
            _changes[field] = next;
          }
        });
      },
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('Chỉnh sửa hồ sơ'),
      leading: BackButton(onPressed: widget.onBack),
    ),
    body: _loading
        ? const Center(child: CircularProgressIndicator())
        : _ProfileColumn(
            children: [
              if (_initialFields == null)
                const _ProfileMessage(
                  message: 'Chưa tải được hồ sơ đã lưu. Dữ liệu nhập dưới đây chỉ dùng để xem thử.',
                ),
              _ProfileSection(
                title: 'Thông tin cá nhân',
                children: [
                  Wrap(
                    spacing: 16,
                    runSpacing: 12,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      _ProfileAvatar(
                        name: _name.text,
                        preview: _preview,
                        url: _avatar == null ? null : widget.imageUri(_avatar!),
                      ),
                      OutlinedButton.icon(
                        onPressed: _picking ? null : _pickAvatar,
                        icon: const Icon(Icons.photo_outlined),
                        label: const Text('Chọn ảnh đại diện'),
                      ),
                      if (_preview != null)
                        TextButton(
                          onPressed: () => setState(() {
                            _preview = null;
                            _imageError = null;
                          }),
                          child: const Text('Bỏ ảnh vừa chọn'),
                        ),
                    ],
                  ),
                  if (_imageError != null)
                    Text(
                      _imageError!,
                      style: const TextStyle(color: AppTokens.error),
                    ),
                  TextField(
                    controller: _name,
                    textInputAction: TextInputAction.next,
                    decoration: const InputDecoration(
                      labelText: 'Tên hiển thị',
                    ),
                  ),
                  TextField(
                    controller: _bio,
                    minLines: 3,
                    maxLines: 5,
                    decoration: const InputDecoration(labelText: 'Giới thiệu'),
                  ),
                  const Text(
                    'Lưu thông tin và ảnh đại diện đang chờ dịch vụ hồ sơ.',
                  ),
                  Wrap(
                    spacing: 12,
                    children: [
                      const FilledButton(
                        onPressed: null,
                        child: Text('Lưu thông tin'),
                      ),
                      TextButton(
                        onPressed: widget.onBack,
                        child: const Text('Hủy chỉnh sửa'),
                      ),
                    ],
                  ),
                ],
              ),
              _ProfileSection(
                title: 'Quyền công khai',
                children: [
                  _visibility('displayName', 'Tên hiển thị'),
                  _visibility('avatarUrl', 'Ảnh đại diện'),
                  _visibility('bio', 'Giới thiệu'),
                  const Text('Email luôn được giữ riêng tư.'),
                  const Text('Lưu quyền công khai đang chờ dịch vụ hồ sơ.'),
                  Wrap(
                    spacing: 12,
                    children: [
                      const FilledButton(
                        onPressed: null,
                        child: Text('Lưu công khai'),
                      ),
                      TextButton(
                        onPressed: widget.onBack,
                        child: const Text('Hủy tùy chỉnh'),
                      ),
                    ],
                  ),
                ],
              ),
            ],
          ),
  );

  @override
  void dispose() {
    _name.dispose();
    _bio.dispose();
    super.dispose();
  }
}

class _ProfileAvatar extends StatelessWidget {
  const _ProfileAvatar({this.name, this.url, this.preview});
  final String? name;
  final Uri? url;
  final Uint8List? preview;

  @override
  Widget build(BuildContext context) {
    final trimmed = name?.trim() ?? '';
    final fallback = CircleAvatar(
      radius: 32,
      child: trimmed.isEmpty
          ? const Icon(Icons.person_outline)
          : Text(trimmed.characters.first.toUpperCase()),
    );
    if (url == null && preview == null) return fallback;
    return ClipOval(
      child: SizedBox.square(
        dimension: 64,
        child: preview != null
            ? Image.memory(
                preview!,
                fit: BoxFit.cover,
                errorBuilder: (_, _, _) => fallback,
              )
            : Image.network(
                url.toString(),
                fit: BoxFit.cover,
                errorBuilder: (_, _, _) => fallback,
              ),
      ),
    );
  }
}

class _ProfileColumn extends StatelessWidget {
  const _ProfileColumn({super.key, required this.children});
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
    padding: const EdgeInsets.all(AppTokens.space16),
    child: Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 760),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final (index, child) in children.indexed) ...[
              if (index > 0) const SizedBox(height: 16),
              child,
            ],
          ],
        ),
      ),
    ),
  );
}

class _ProfileSection extends StatelessWidget {
  const _ProfileSection({this.title, required this.children});
  final String? title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Material(
    color: AppTokens.surface,
    shape: RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(AppTokens.panelRadius),
      side: const BorderSide(color: AppTokens.border),
    ),
    clipBehavior: Clip.antiAlias,
    child: Padding(
      padding: const EdgeInsets.all(AppTokens.space24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          if (title != null)
            Text(title!, style: Theme.of(context).textTheme.titleLarge),
          ...children,
        ],
      ),
    ),
  );
}

class _ProfileMessage extends StatelessWidget {
  const _ProfileMessage({required this.message, this.retry});
  final String message;
  final VoidCallback? retry;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: BoxDecoration(
      color: AppTokens.canvas,
      borderRadius: BorderRadius.circular(AppTokens.controlRadius),
    ),
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Row(
        children: [
          Expanded(child: Text(message)),
          if (retry != null)
            TextButton(onPressed: retry, child: const Text('Thử lại')),
        ],
      ),
    ),
  );
}

class _ProfileStatCell extends StatelessWidget {
  const _ProfileStatCell({required this.count, required this.label});
  final int count;
  final String label;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: AppTokens.space4),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          '$count',
          style: const TextStyle(
            fontFamily: AppTokens.headingFont,
            fontSize: 20,
            fontWeight: FontWeight.w700,
            color: AppTokens.ink,
          ),
        ),
        const SizedBox(height: 2),
        Text(
          label,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          textAlign: TextAlign.center,
          style: const TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w500,
            color: AppTokens.muted,
          ),
        ),
      ],
    ),
  );
}

class _ProfilePostPhotoCard extends StatelessWidget {
  const _ProfilePostPhotoCard({
    super.key,
    required this.post,
    required this.imageUri,
    required this.onTap,
  });

  final ProfilePost post;
  final Uri Function(String) imageUri;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final String? raw = post.imageUrl;
    final String resolved = (raw != null && raw.isNotEmpty)
        ? imageUri(raw).toString()
        : '';
    return Material(
      color: AppTokens.canvas,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        side: const BorderSide(color: AppTokens.border),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        hoverColor: AppTokens.canvasWarm,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AspectRatio(
              aspectRatio: 16 / 10,
              child: resolved.isEmpty
                  ? const DecoratedBox(
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topLeft,
                          end: Alignment.bottomRight,
                          colors: <Color>[
                            AppTokens.imageGoldStart,
                            AppTokens.imageGoldEnd,
                          ],
                        ),
                      ),
                      child: Center(
                        child: Icon(
                          Icons.restaurant_menu_outlined,
                          size: 28,
                          color: AppTokens.surface,
                        ),
                      ),
                    )
                  : Image.network(
                      resolved,
                      fit: BoxFit.cover,
                      errorBuilder: (_, _, _) => const ColoredBox(
                        color: AppTokens.canvasWarm,
                        child: Center(
                          child: Icon(
                            Icons.restaurant_menu_outlined,
                            size: 26,
                            color: AppTokens.muted,
                          ),
                        ),
                      ),
                    ),
            ),
            Padding(
              padding: const EdgeInsets.all(AppTokens.space12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    post.title ?? post.caption ?? 'Bài viết',
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontFamily: AppTokens.headingFont,
                      fontSize: 16.5,
                      fontWeight: FontWeight.w700,
                      color: AppTokens.ink,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Row(
                    children: [
                      const Icon(
                        Icons.favorite_border_rounded,
                        size: 14,
                        color: AppTokens.muted,
                      ),
                      const SizedBox(width: 4),
                      Expanded(
                        child: Text(
                          '${post.likeCount} lượt thích',
                          style: const TextStyle(
                            fontSize: 12.5,
                            color: AppTokens.muted,
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ProfilePostThumb extends StatelessWidget {
  const _ProfilePostThumb({required this.imageUrl, required this.imageUri});

  final String? imageUrl;
  final Uri Function(String) imageUri;

  @override
  Widget build(BuildContext context) {
    final String? raw = imageUrl;
    final String resolved = (raw != null && raw.isNotEmpty)
        ? imageUri(raw).toString()
        : '';
    return ClipRRect(
      borderRadius: BorderRadius.circular(AppTokens.innerRadius),
      child: SizedBox(
        width: 52,
        height: 52,
        child: resolved.isEmpty
            ? const ColoredBox(
                color: AppTokens.canvasWarm,
                child: Icon(
                  Icons.restaurant_menu_outlined,
                  size: 20,
                  color: AppTokens.ink,
                ),
              )
            : Image.network(
                resolved,
                fit: BoxFit.cover,
                errorBuilder: (_, _, _) => const ColoredBox(
                  color: AppTokens.canvasWarm,
                  child: Icon(
                    Icons.restaurant_menu_outlined,
                    size: 20,
                    color: AppTokens.ink,
                  ),
                ),
              ),
      ),
    );
  }
}

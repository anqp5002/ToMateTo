import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/failure/app_failure.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/app_panel.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/labeled_field.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import '../compose/post_editor_controller.dart';
import 'content_tokens.dart';
import 'post_detail_screen.dart';

/// Shared form fields for creating and editing a post (MH-08 & MH-09).
class PostFormFields extends StatelessWidget {
  const PostFormFields({
    super.key,
    required this.dishNameController,
    required this.restaurantController,
    required this.addressController,
    required this.captionController,
    required this.ingredientsController,
    required this.stepsController,
    required this.priceRange,
    required this.onPriceChanged,
    required this.imageSection,
    this.dishNameError,
    this.enabled = true,
  });

  static const Map<String, String> priceLabels = <String, String>{
    'UNDER_50K': 'Dưới 50.000đ',
    'FROM_50K_TO_100K': '50.000–100.000đ',
    'FROM_100K_TO_200K': '100.000–200.000đ',
    'ABOVE_200K': 'Trên 200.000đ',
  };

  final TextEditingController dishNameController;
  final TextEditingController restaurantController;
  final TextEditingController addressController;
  final TextEditingController captionController;
  final TextEditingController ingredientsController;
  final TextEditingController stepsController;
  final String? priceRange;
  final ValueChanged<String?>? onPriceChanged;
  final Widget imageSection;
  final String? dishNameError;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final normalizedPrice = priceLabels.containsKey(priceRange)
        ? priceRange
        : null;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LabeledField(
          label: 'Tên món (bắt buộc)',
          hint: 'Phở bò',
          error: dishNameError,
          controller: dishNameController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        imageSection,
        const SizedBox(height: AppTokens.space16),
        Text(
          'Địa điểm ăn quán',
          style: Theme.of(context).textTheme.titleMedium,
        ),
        const SizedBox(height: AppTokens.space8),
        LabeledField(
          label: 'Quán (tùy chọn)',
          hint: 'Tên quán',
          controller: restaurantController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        const Text(
          'Khoảng giá (tùy chọn)',
          style: TextStyle(
            fontSize: 14.5,
            fontWeight: FontWeight.w600,
            color: AppTokens.ink,
          ),
        ),
        const SizedBox(height: AppTokens.space8),
        DropdownButtonFormField<String?>(
          initialValue: normalizedPrice,
          isExpanded: true,
          decoration: InputDecoration(
            filled: true,
            fillColor: AppTokens.surface,
            contentPadding: const EdgeInsets.symmetric(
              horizontal: AppTokens.space12,
              vertical: AppTokens.space12,
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(AppTokens.controlRadius),
              borderSide: const BorderSide(color: AppTokens.controlBorder),
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(AppTokens.controlRadius),
              borderSide: const BorderSide(color: AppTokens.focus, width: 1.5),
            ),
            disabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(AppTokens.controlRadius),
              borderSide: const BorderSide(color: AppTokens.border),
            ),
          ),
          items: [
            const DropdownMenuItem<String?>(
              value: null,
              child: Text('Chưa chọn'),
            ),
            for (final entry in priceLabels.entries)
              DropdownMenuItem<String?>(
                value: entry.key,
                child: Text(entry.value),
              ),
          ],
          onChanged: enabled ? onPriceChanged : null,
        ),
        const SizedBox(height: AppTokens.space16),
        LabeledField(
          label: 'Địa chỉ (tùy chọn)',
          hint: 'Ví dụ 13 Lý Quốc Sư',
          controller: addressController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        const Divider(height: 1, color: AppTokens.border),
        const SizedBox(height: AppTokens.space16),
        LabeledField(
          label: 'Cảm nhận (tùy chọn)',
          hint: 'Bạn thấy món này thế nào?',
          minLines: 2,
          controller: captionController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        const Divider(height: 1, color: AppTokens.border),
        const SizedBox(height: AppTokens.space16),
        const Text(
          'Công thức tự nấu (tùy chọn)',
          style: TextStyle(
            fontFamily: AppTokens.headingFont,
            fontSize: 18,
            fontWeight: FontWeight.w700,
            color: AppTokens.ink,
          ),
        ),
        const SizedBox(height: AppTokens.space12),
        LabeledField(
          label: 'Nguyên liệu (tùy chọn)',
          hint: 'Mỗi dòng một nguyên liệu, ví dụ: 200 g thịt bò',
          minLines: 2,
          controller: ingredientsController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        LabeledField(
          label: 'Các bước (tùy chọn)',
          hint: 'Mỗi dòng một bước, ví dụ: Đun sôi nước dùng',
          minLines: 2,
          controller: stepsController,
          enabled: enabled,
        ),
      ],
    );
  }
}

class ComposeScreen extends StatefulWidget {
  const ComposeScreen({
    super.key,
    required this.gateway,
    this.draft,
    this.confirmDiscard = false,
    this.onCreated,
    this.onOpenPost,
  });
  final Map<String, dynamic>? draft;
  final bool confirmDiscard;
  final ValueChanged<PostData>? onCreated;
  final ValueChanged<String>? onOpenPost;

  final ContentGateway gateway;

  @override
  State<ComposeScreen> createState() => ComposeScreenState();
}

class ComposeScreenState extends State<ComposeScreen> {
  late final PostEditorController controller = PostEditorController(
    widget.gateway,
  );
  final name = TextEditingController();
  final caption = TextEditingController();
  final address = TextEditingController();
  final restaurant = TextEditingController();
  final ingredients = TextEditingController();
  final steps = TextEditingController();
  String? price;
  String? _nameError;
  bool _finished = false;
  Future<bool>? _exit;

  Future<bool> confirmExit() {
    final hasDraft =
        [
          name,
          caption,
          address,
          restaurant,
          ingredients,
          steps,
        ].any((field) => field.text.trim().isNotEmpty) ||
        price != null ||
        controller.images.isNotEmpty;
    if (!widget.confirmDiscard || !hasDraft || _finished) {
      return Future.value(true);
    }
    return _exit ??= showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Bỏ bản nháp?'),
        content: const Text('Nội dung chưa đăng sẽ bị bỏ.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialog, false),
            child: const Text('Tiếp tục soạn'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialog, true),
            child: const Text('Bỏ bản nháp'),
          ),
        ],
      ),
    ).then((value) => value == true).whenComplete(() => _exit = null);
  }

  void _cancel() => Navigator.of(context).pop();

  void _finish(Object result) {
    _finished = true;
    final onCreated = widget.onCreated;
    if (onCreated != null && result is PostData) {
      onCreated(result);
      return;
    }
    Navigator.of(context).pop(result);
  }

  @override
  void initState() {
    super.initState();
    final draft = widget.draft;
    if (draft != null) {
      name.text = draft['dishName'] as String? ?? '';
      caption.text = draft['caption'] as String? ?? '';
      restaurant.text = draft['restaurantName'] as String? ?? '';
      final recipe = draft['recipe'];
      if (recipe is Map) {
        ingredients.text = (recipe['ingredients'] as List?)?.join('\n') ?? '';
        steps.text = (recipe['instructions'] as List?)?.join('\n') ?? '';
      }
    }
    name.addListener(_clearNameErrorIfFilled);
  }

  void _clearNameErrorIfFilled() {
    if (_nameError != null && name.text.trim().isNotEmpty) {
      setState(() => _nameError = null);
    }
  }

  @override
  void dispose() {
    name.removeListener(_clearNameErrorIfFilled);
    for (final field in [
      name,
      caption,
      address,
      restaurant,
      ingredients,
      steps,
    ]) {
      field.dispose();
    }
    controller.dispose();
    super.dispose();
  }

  Future<void> pick() async {
    final files = await ImagePicker().pickMultiImage(limit: 5);
    for (final file in files) {
      if (!mounted || controller.images.length >= 5) return;
      if (await file.length() > 10 * 1024 * 1024) {
        if (mounted) {
          ScaffoldMessenger.of(context)
              .showSnackBar(const SnackBar(content: Text('Ảnh vượt 10 MB.')));
        }
        continue;
      }
      await controller.add(await file.readAsBytes(), file.name);
    }
  }

  Future<void> confirmResend() async {
    if (!controller.canConfirmResend) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: const Text('Đăng lại bài viết?'),
        content: const Text(
          'Bài trước có thể đã được lưu. Nếu tiếp tục, bạn có thể tạo hai bài giống nhau.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialog, false),
            child: const Text('Quay lại'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialog, true),
            child: const Text('Vẫn đăng lại'),
          ),
        ],
      ),
    );
    if (mounted && confirmed == true) await submit(confirmedResend: true);
  }

  Future<void> submit({bool confirmedResend = false}) async {
    final trimmedName = name.text.trim();
    if (trimmedName.isEmpty) {
      setState(() => _nameError = 'Vui lòng nhập tên món.');
      return;
    }
    if (_nameError != null) {
      setState(() => _nameError = null);
    }

    final trimmedCaption = caption.text.trim();
    final trimmedAddress = address.text.trim();
    final trimmedRestaurant = restaurant.text.trim();
    final ingredientList = ingredients.text
        .split('\n')
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty)
        .toList();
    final instructionList = steps.text
        .split('\n')
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty)
        .toList();

    final post = await controller.submit({
      'dishName': trimmedName,
      if (trimmedCaption.isNotEmpty) 'caption': trimmedCaption,
      if (trimmedAddress.isNotEmpty) 'address': trimmedAddress,
      if (trimmedRestaurant.isNotEmpty) 'restaurantName': trimmedRestaurant,
      if (price != null) 'priceRange': price,
      if (ingredientList.isNotEmpty || instructionList.isNotEmpty)
        'recipe': {
          'ingredients': ingredientList,
          'instructions': instructionList,
        },
    }, confirmedResend: confirmedResend);
    if (!mounted) return;
    if (post != null) {
      _finish(post);
    } else if (controller.outcomeUnknown) {
      await controller.checkRecentPosts(trimmedName, trimmedCaption);
    }
  }

  Widget _buildImageTile(UploadDraft image) {
    final bool canRemove = !controller.busy && !controller.outcomeUnknown;
    return Stack(
      fit: StackFit.expand,
      children: [
        Image.memory(
          image.bytes,
          fit: BoxFit.cover,
          errorBuilder: (_, error, trace) => const ColoredBox(
            color: ContentTokens.chipBackground,
            child: Center(
              child: Icon(Icons.broken_image, color: AppTokens.muted),
            ),
          ),
        ),
        if (image.busy)
          ColoredBox(
            color: AppTokens.ink.withValues(alpha: 0.35),
            child: const Center(
              child: SizedBox(
                width: 24,
                height: 24,
                child: CircularProgressIndicator(
                  strokeWidth: 2.5,
                  color: AppTokens.surface,
                ),
              ),
            ),
          ),
        if (image.failed)
          Positioned(
            left: AppTokens.space8,
            right: AppTokens.space8,
            bottom: AppTokens.space8,
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: AppTokens.errorBackground.withValues(alpha: 0.95),
                borderRadius: BorderRadius.circular(AppTokens.controlRadius),
              ),
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppTokens.space8,
                  vertical: AppTokens.space4,
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        switch (image.failure?.kind) {
                          FailureKind.validation => 'Ảnh không hợp lệ.',
                          FailureKind.unauthenticated => 'Cần đăng nhập lại.',
                          FailureKind.serviceUnavailable =>
                            ServiceUnavailableBanner.defaultMessage,
                          _ => 'Tải ảnh lỗi.',
                        },
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          fontSize: AppTokens.label,
                          color: AppTokens.error,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    TextButton(
                      onPressed: () => controller.upload(image),
                      style: TextButton.styleFrom(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppTokens.space8,
                        ),
                        minimumSize: Size.zero,
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                      child: const Text('Tải ảnh lại'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        if (canRemove)
          Positioned(
            top: AppTokens.space8,
            right: AppTokens.space8,
            child: Tooltip(
              message: 'Bỏ ảnh',
              child: Material(
                color: AppTokens.ink.withValues(alpha: 0.65),
                shape: const CircleBorder(),
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                  onTap: () => controller.remove(image),
                  child: const Padding(
                    padding: EdgeInsets.all(AppTokens.space4),
                    child: Icon(
                      Icons.close,
                      size: 18,
                      color: AppTokens.surface,
                    ),
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildImageCollagePreview(List<UploadDraft> images) {
    const double gap = 2;
    Widget content;
    if (images.length == 1) {
      content = _buildImageTile(images[0]);
    } else if (images.length == 2) {
      content = Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(child: _buildImageTile(images[0])),
          const SizedBox(width: gap),
          Expanded(child: _buildImageTile(images[1])),
        ],
      );
    } else if (images.length == 3) {
      content = Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(flex: 3, child: _buildImageTile(images[0])),
          const SizedBox(height: gap),
          Expanded(
            flex: 2,
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: _buildImageTile(images[1])),
                const SizedBox(width: gap),
                Expanded(child: _buildImageTile(images[2])),
              ],
            ),
          ),
        ],
      );
    } else if (images.length == 4) {
      content = Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: _buildImageTile(images[0])),
                const SizedBox(width: gap),
                Expanded(child: _buildImageTile(images[1])),
              ],
            ),
          ),
          const SizedBox(height: gap),
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: _buildImageTile(images[2])),
                const SizedBox(width: gap),
                Expanded(child: _buildImageTile(images[3])),
              ],
            ),
          ),
        ],
      );
    } else {
      content = Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(
            flex: 3,
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: _buildImageTile(images[0])),
                const SizedBox(width: gap),
                Expanded(child: _buildImageTile(images[1])),
              ],
            ),
          ),
          const SizedBox(height: gap),
          Expanded(
            flex: 2,
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: _buildImageTile(images[2])),
                const SizedBox(width: gap),
                Expanded(child: _buildImageTile(images[3])),
                const SizedBox(width: gap),
                Expanded(child: _buildImageTile(images[4])),
              ],
            ),
          ),
        ],
      );
    }

    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 560),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        child: AspectRatio(aspectRatio: 4 / 3, child: content),
      ),
    );
  }

  Widget _buildImageSection() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        OutlinedButton.icon(
          icon: const Icon(Icons.photo_library_outlined),
          label: const Text('Chọn ảnh'),
          onPressed:
              controller.busy ||
                  controller.outcomeUnknown ||
                  controller.images.length >= 5
              ? null
              : pick,
        ),
        const Text('JPG, PNG, WebP · tối đa 10 MB mỗi ảnh'),
        if (controller.images.isNotEmpty) ...[
          const SizedBox(height: AppTokens.space12),
          _buildImageCollagePreview(controller.images),
        ],
      ],
    );
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (context, _) {
      final submitDisabled =
          controller.busy ||
          controller.outcomeUnknown ||
          controller.images.any(
            (i) => i.busy || i.failed || i.uploadId == null,
          );

      return Scaffold(
        backgroundColor: AppTokens.canvas,
        appBar: BrandHeader(
          leading: widget.confirmDiscard
              ? IconButton(
                  icon: const Icon(Icons.arrow_back),
                  tooltip: 'Quay lại',
                  onPressed: _cancel,
                )
              : null,
        ),
        body: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(vertical: AppTokens.space12),
          child: AppPanel(
            title: 'Tạo bài đăng',
            subtitle: 'Tên món bắt buộc; ảnh, quán và công thức là tùy chọn.',
            maxWidth: 720,
            children: [
              PostFormFields(
                dishNameController: name,
                restaurantController: restaurant,
                addressController: address,
                captionController: caption,
                ingredientsController: ingredients,
                stepsController: steps,
                priceRange: price,
                onPriceChanged: (value) => setState(() => price = value),
                imageSection: _buildImageSection(),
                dishNameError: _nameError,
                enabled: !controller.busy && !controller.outcomeUnknown,
              ),
              if (controller.outcomeUnknown) ...[
                const SizedBox(height: AppTokens.space16),
                Container(
                  padding: const EdgeInsets.all(AppTokens.space12),
                  decoration: BoxDecoration(
                    color: AppTokens.errorBackground,
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Chưa xác nhận được kết quả đăng bài. Bản nháp vẫn được giữ trên màn hình này.',
                      ),
                      if (controller.checkingPosts)
                        const Text('Đang kiểm tra bài viết gần đây…')
                      else ...[
                        if (controller.checkFailed)
                          const Text(
                            'Chưa tải được bài viết của bạn. Hãy kiểm tra lại trước khi đăng lại.',
                          )
                        else if (controller.possibleMatches?.isNotEmpty ??
                            false) ...[
                          const Text(
                            'Có bài trùng tên món và cảm nhận. Hãy mở để kiểm tra.',
                          ),
                          for (final candidate in controller.possibleMatches!)
                            TextButton(
                              onPressed: () {
                                final openPost = widget.onOpenPost;
                                if (openPost != null) {
                                  openPost(candidate.id);
                                  return;
                                }
                                Navigator.of(context).push(
                                  MaterialPageRoute<bool>(
                                    builder: (_) => PostDetailScreen(
                                      id: candidate.id,
                                      gateway: widget.gateway,
                                    ),
                                  ),
                                );
                              },
                              child: Text(
                                'Xem bài ${candidate.dishName} (#${candidate.id})',
                              ),
                            ),
                          TextButton(
                            onPressed: () => _finish(true),
                            child: const Text('Bài đã có, về bảng tin'),
                          ),
                        ] else
                          const Text(
                            'Chưa thấy bài tương tự trong các bài gần đây. Bài có thể chưa hiển thị.',
                          ),
                        TextButton(
                          onPressed: () => controller.checkRecentPosts(
                            name.text.trim(),
                            caption.text.trim(),
                          ),
                          child: const Text('Kiểm tra lại'),
                        ),
                        if (controller.canConfirmResend)
                          TextButton(
                            onPressed: confirmResend,
                            child: const Text('Đăng lại…'),
                          ),
                      ],
                    ],
                  ),
                ),
              ] else if (controller.failure != null) ...[
                const SizedBox(height: AppTokens.space16),
                Container(
                  padding: const EdgeInsets.all(AppTokens.space12),
                  decoration: BoxDecoration(
                    color: AppTokens.errorBackground,
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                  ),
                  child: const Text(
                    'Chưa đăng được bài. Vui lòng kiểm tra dữ liệu và thử lại.',
                    style: TextStyle(
                      fontSize: AppTokens.body,
                      color: AppTokens.error,
                    ),
                  ),
                ),
              ],
              const SizedBox(height: AppTokens.space16),
              Wrap(
                spacing: AppTokens.space8,
                runSpacing: AppTokens.space8,
                children: [
                  PrimaryButton(
                    label: controller.busy ? 'Đang đăng…' : 'Đăng bài',
                    onPressed: submitDisabled ? null : submit,
                  ),
                  SecondaryButton(label: 'Hủy', onPressed: _cancel),
                ],
              ),
            ],
          ),
        ),
      );
    },
  );
}

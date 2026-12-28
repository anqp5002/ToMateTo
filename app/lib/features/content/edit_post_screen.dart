import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/failure/app_failure.dart';
import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/app_panel.dart';
import '../../shared/widgets/brand_header.dart';
import '../../shared/widgets/service_unavailable_banner.dart';
import '../compose/post_editor_controller.dart';
import 'compose_screen.dart';
import 'content_tokens.dart';

class EditPostScreen extends StatefulWidget {
  const EditPostScreen({super.key, required this.post, this.gateway});

  final PostData post;
  final ContentGateway? gateway;

  @override
  State<EditPostScreen> createState() => _EditPostScreenState();
}

class _EditPostScreenState extends State<EditPostScreen> {
  late final PostEditorController? controller = widget.gateway == null
      ? null
      : PostEditorController(widget.gateway!, post: widget.post);
  late final TextEditingController name;
  late final TextEditingController restaurant;
  late final TextEditingController address;
  late final TextEditingController caption;
  late final TextEditingController ingredients;
  late final TextEditingController steps;
  String? price;
  String? _nameError;

  @override
  void initState() {
    super.initState();
    final post = widget.post;
    final restaurantData = post.json['restaurant'] as Map<String, Object?>?;
    final recipe = post.json['recipe'] as Map<String, Object?>?;
    final ingredientList = recipe?['ingredients'] as List<Object?>? ?? const [];
    final instructionList =
        recipe?['instructions'] as List<Object?>? ?? const [];

    name = TextEditingController(text: post.dishName);
    name.addListener(_clearNameErrorIfFilled);
    restaurant = TextEditingController(
      text: restaurantData?['name'] as String? ?? '',
    );
    address = TextEditingController(text: post.address);
    caption = TextEditingController(text: post.caption);
    ingredients = TextEditingController(
      text: ingredientList.map((e) => '$e').join('\n'),
    );
    steps = TextEditingController(
      text: instructionList.map((e) => '$e').join('\n'),
    );
    price = PostFormFields.priceLabels.containsKey(post.priceRange)
        ? post.priceRange
        : null;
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
      restaurant,
      address,
      caption,
      ingredients,
      steps,
    ]) {
      field.dispose();
    }
    controller?.dispose();
    super.dispose();
  }

  Future<void> pick() async {
    final activeController = controller;
    if (activeController == null) return;
    final files = await ImagePicker().pickMultiImage(limit: 5);
    for (final file in files) {
      if (!mounted || activeController.images.length >= 5) return;
      if (await file.length() > 10 * 1024 * 1024) {
        if (mounted) {
          ScaffoldMessenger.of(context)
              .showSnackBar(const SnackBar(content: Text('Ảnh vượt 10 MB.')));
        }
        continue;
      }
      await activeController.add(await file.readAsBytes(), file.name);
    }
  }

  Future<void> submit() async {
    final activeController = controller;
    if (activeController == null) return;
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

    final updated = await activeController.submit({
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
    });
    if (mounted && updated != null) {
      Navigator.of(context).pop(updated);
    }
  }

  Widget _buildImageItem(UploadDraft image) {
    final activeController = controller;
    final bool canRemove =
        activeController != null &&
        !activeController.busy &&
        !activeController.outcomeUnknown;
    final String? url = image.url;
    final String resolvedUrl =
        widget.gateway != null && url != null && url.isNotEmpty
        ? widget.gateway!.imageUri(url).toString()
        : (url ?? '');

    final Widget preview = image.imageId != null
        ? (resolvedUrl.isEmpty
              ? const SizedBox(
                  height: 120,
                  child: Center(child: Icon(Icons.image_outlined)),
                )
              : Image.network(
                  resolvedUrl,
                  height: 120,
                  width: double.infinity,
                  fit: BoxFit.cover,
                  errorBuilder: (_, error, trace) => const SizedBox(
                    height: 120,
                    child: Center(child: Icon(Icons.broken_image)),
                  ),
                ))
        : Image.memory(
            image.bytes,
            height: 120,
            width: double.infinity,
            fit: BoxFit.cover,
            errorBuilder: (_, error, trace) => const ColoredBox(
              color: ContentTokens.chipBackground,
              child: SizedBox(
                height: 120,
                child: Center(
                  child: Icon(Icons.broken_image, color: AppTokens.muted),
                ),
              ),
            ),
          );

    return Container(
      decoration: BoxDecoration(
        color: AppTokens.surface,
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        border: Border.all(color: AppTokens.border),
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        child: Stack(
          children: [
            preview,
            if (image.busy)
              Positioned.fill(
                child: ColoredBox(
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
              ),
            if (image.failed)
              Positioned(
                left: AppTokens.space8,
                right: AppTokens.space8,
                bottom: AppTokens.space8,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: AppTokens.errorBackground.withValues(alpha: 0.95),
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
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
                            image.failure?.kind ==
                                    FailureKind.serviceUnavailable
                                ? ServiceUnavailableBanner.defaultMessage
                                : image.failureMessage,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: AppTokens.label,
                              color: AppTokens.error,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                        if (activeController != null)
                          TextButton(
                            onPressed: () => activeController.upload(image),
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
                      onTap: () => activeController.remove(image),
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
        ),
      ),
    );
  }

  Widget _buildImageSection() {
    final activeController = controller;
    final bool canPick =
        activeController != null &&
        !activeController.busy &&
        !activeController.outcomeUnknown &&
        activeController.images.length < 5;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: AppTokens.space8,
          runSpacing: AppTokens.space8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            SecondaryButton(
              label: 'Chọn ảnh',
              onPressed: canPick ? pick : null,
            ),
            if (activeController == null ||
                activeController.images.any((i) => i.imageId != null))
              const AppChip('Ảnh hiện tại'),
          ],
        ),
        const SizedBox(height: AppTokens.space8),
        const Text(
          'JPEG, PNG hoặc WebP · tối đa 10 MB mỗi ảnh.',
          style: TextStyle(fontSize: AppTokens.label, color: AppTokens.muted),
        ),
        if (activeController != null && activeController.images.isNotEmpty) ...[
          const SizedBox(height: AppTokens.space12),
          for (final image in activeController.images) ...[
            _buildImageItem(image),
            const SizedBox(height: AppTokens.space8),
          ],
        ] else if (activeController == null &&
            widget.post.images.isNotEmpty) ...[
          const SizedBox(height: AppTokens.space12),
          for (final image in widget.post.images) ...[
            _ExistingImagePreview(
              url: image['url'] as String? ?? '',
              gateway: widget.gateway,
            ),
            const SizedBox(height: AppTokens.space8),
          ],
        ],
      ],
    );
  }

  Widget _buildBody(BuildContext context) {
    final activeController = controller;
    final bool busy = activeController?.busy ?? false;
    final bool outcomeUnknown = activeController?.outcomeUnknown ?? false;
    final bool saveDisabled =
        activeController == null || !activeController.canSubmit;

    return Scaffold(
      backgroundColor: AppTokens.canvas,
      appBar: const BrandHeader(),
      body: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(vertical: AppTokens.space12),
        child: AppPanel(
          title: 'Chỉnh sửa bài',
          subtitle: 'Cập nhật nội dung, quán ăn hoặc danh sách ảnh hiện có.',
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
              enabled: !busy && !outcomeUnknown,
            ),
            if (outcomeUnknown) ...[
              const SizedBox(height: AppTokens.space16),
              Container(
                padding: const EdgeInsets.all(AppTokens.space12),
                decoration: BoxDecoration(
                  color: AppTokens.errorBackground,
                  borderRadius: BorderRadius.circular(AppTokens.controlRadius),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Chưa nhận được kết quả cập nhật bài. Hãy kiểm tra bài viết trước khi lưu lại.',
                      style: TextStyle(
                        fontSize: AppTokens.body,
                        color: AppTokens.error,
                      ),
                    ),
                    const SizedBox(height: AppTokens.space8),
                    SecondaryButton(
                      label: 'Quay lại bài viết',
                      onPressed: () => Navigator.of(context).pop(),
                    ),
                  ],
                ),
              ),
            ] else if (activeController?.failure != null) ...[
              const SizedBox(height: AppTokens.space16),
              if (activeController!.failure!.kind ==
                  FailureKind.serviceUnavailable)
                ServiceUnavailableBanner(onRetry: saveDisabled ? null : submit)
              else
                Container(
                  padding: const EdgeInsets.all(AppTokens.space12),
                  decoration: BoxDecoration(
                    color: AppTokens.errorBackground,
                    borderRadius: BorderRadius.circular(
                      AppTokens.controlRadius,
                    ),
                  ),
                  child: const Text(
                    'Chưa lưu được thay đổi. Vui lòng kiểm tra dữ liệu và thử lại.',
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
                  label: busy ? 'Đang lưu…' : 'Lưu thay đổi',
                  onPressed: saveDisabled ? null : submit,
                ),
                SecondaryButton(
                  label: 'Hủy',
                  onPressed: () => Navigator.of(context).pop(),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final activeController = controller;
    if (activeController == null) {
      return _buildBody(context);
    }
    return ListenableBuilder(
      listenable: activeController,
      builder: (context, _) => _buildBody(context),
    );
  }
}

class _ExistingImagePreview extends StatelessWidget {
  const _ExistingImagePreview({required this.url, this.gateway});

  final String url;
  final ContentGateway? gateway;

  @override
  Widget build(BuildContext context) {
    final resolvedUrl = gateway != null && url.isNotEmpty
        ? gateway!.imageUri(url).toString()
        : url;

    return Container(
      decoration: BoxDecoration(
        color: AppTokens.surface,
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        border: Border.all(color: AppTokens.border),
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppTokens.controlRadius),
        child: resolvedUrl.isEmpty
            ? const SizedBox(
                height: 120,
                child: Center(child: Icon(Icons.image_outlined)),
              )
            : Image.network(
                resolvedUrl,
                height: 120,
                width: double.infinity,
                fit: BoxFit.cover,
                errorBuilder: (_, error, trace) => const SizedBox(
                  height: 120,
                  child: Center(child: Icon(Icons.broken_image)),
                ),
              ),
      ),
    );
  }
}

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
        LabeledField(
          label: 'Quán (tùy chọn)',
          hint: 'Tên quán',
          controller: restaurantController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        const Text(
          'Khoảng giá',
          style: TextStyle(
            fontSize: AppTokens.body,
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
        LabeledField(
          label: 'Cảm nhận (tùy chọn)',
          hint: 'Bạn thấy món này thế nào?',
          minLines: 2,
          controller: captionController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        LabeledField(
          label: 'Nguyên liệu (tùy chọn)',
          minLines: 2,
          controller: ingredientsController,
          enabled: enabled,
        ),
        const SizedBox(height: AppTokens.space16),
        LabeledField(
          label: 'Các bước (tùy chọn)',
          minLines: 2,
          controller: stepsController,
          enabled: enabled,
        ),
      ],
    );
  }
}

class ComposeScreen extends StatefulWidget {
  const ComposeScreen({super.key, required this.gateway, this.draft});
  final Map<String, dynamic>? draft;

  final ContentGateway gateway;

  @override
  State<ComposeScreen> createState() => _ComposeScreenState();
}

class _ComposeScreenState extends State<ComposeScreen> {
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

  Future<void> submit() async {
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
    });
    if (mounted && post != null) Navigator.of(context).pop(post);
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
        SecondaryButton(
          label: 'Chọn ảnh',
          onPressed:
              controller.busy ||
                  controller.outcomeUnknown ||
                  controller.images.length >= 5
              ? null
              : pick,
        ),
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
        appBar: const BrandHeader(),
        body: SingleChildScrollView(
          child: AppPanel(
            title: 'Tạo bài đăng',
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
                        'Chưa nhận được kết quả đăng bài. Hãy kiểm tra bài của bạn trước khi đăng lại.',
                        style: TextStyle(
                          fontSize: AppTokens.body,
                          color: AppTokens.error,
                        ),
                      ),
                      const SizedBox(height: AppTokens.space8),
                      SecondaryButton(
                        label: 'Kiểm tra bài viết của bạn',
                        onPressed: () => Navigator.of(context).pop(true),
                      ),
                    ],
                  ),
                ),
              ] else if (controller.failure != null) ...[
                const SizedBox(height: AppTokens.space16),
                if (controller.failure!.kind == FailureKind.serviceUnavailable)
                  ServiceUnavailableBanner(
                    onRetry: submitDisabled ? null : submit,
                  )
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
    },
  );
}

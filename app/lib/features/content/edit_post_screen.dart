import 'package:flutter/material.dart';

import '../../core/theme/app_tokens.dart';
import '../../repositories/content_repository.dart';
import '../../shared/widgets/app_buttons.dart';
import '../../shared/widgets/app_chip.dart';
import '../../shared/widgets/app_panel.dart';
import '../../shared/widgets/brand_header.dart';
import 'compose_screen.dart';

class EditPostScreen extends StatefulWidget {
  const EditPostScreen({super.key, required this.post, this.gateway});

  final PostData post;
  final ContentGateway? gateway;

  @override
  State<EditPostScreen> createState() => _EditPostScreenState();
}

class _EditPostScreenState extends State<EditPostScreen> {
  late final TextEditingController name;
  late final TextEditingController restaurant;
  late final TextEditingController address;
  late final TextEditingController caption;
  late final TextEditingController ingredients;
  late final TextEditingController steps;
  String? price;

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

  @override
  void dispose() {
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
    super.dispose();
  }

  Widget _buildImageSection() {
    final images = widget.post.images;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Wrap(
          spacing: AppTokens.space8,
          runSpacing: AppTokens.space8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            SecondaryButton(label: 'Chọn ảnh', onPressed: null),
            AppChip('Ảnh hiện tại'),
          ],
        ),
        const SizedBox(height: AppTokens.space8),
        const Text(
          'JPEG, PNG hoặc WebP · tối đa 10 MB mỗi ảnh.',
          style: TextStyle(fontSize: AppTokens.label, color: AppTokens.muted),
        ),
        if (images.isNotEmpty) ...[
          const SizedBox(height: AppTokens.space12),
          for (final image in images) ...[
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

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTokens.canvas,
      appBar: const BrandHeader(),
      body: SingleChildScrollView(
        child: AppPanel(
          title: 'Chỉnh sửa bài',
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
            ),
            const SizedBox(height: AppTokens.space16),
            Wrap(
              spacing: AppTokens.space8,
              runSpacing: AppTokens.space8,
              children: [
                const PrimaryButton(label: 'Lưu thay đổi', onPressed: null),
                SecondaryButton(
                  label: 'Hủy',
                  onPressed: () => Navigator.of(context).pop(),
                ),
              ],
            ),
            const SizedBox(height: AppTokens.space8),
            const Text(
              'Chưa hỗ trợ lưu ở phiên bản này',
              style: TextStyle(
                fontSize: AppTokens.label,
                color: AppTokens.muted,
              ),
            ),
          ],
        ),
      ),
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

import 'package:flutter_test/flutter_test.dart';
import 'package:tomateto/features/taste/meal_trail.dart';
import 'package:tomateto/features/taste/taste_models.dart';
import 'package:tomateto/repositories/content_repository.dart';

TasteHit candidate(
  String title,
  double score, {
  bool recipe = false,
  TasteEvidence evidence = TasteEvidence.supported,
}) => TasteHit(
  token: title,
  post: PostData({
    'id': title,
    'dishName': title,
    'images': <Object?>[],
    if (recipe)
      'recipe': {
        'ingredients': ['Gà'],
      }
    else
      'restaurant': {'name': 'Bếp Việt'},
  }),
  matchScore: score,
  matchedAxes: const [TasteAxis.spicy, TasteAxis.sweet],
  missingAxes: const [],
  calibratedAxes: const [],
  reasons: const [TasteReason.profileMatch],
  evidence: evidence,
);
void main() {
  final start = DateTime.utc(2027);
  final top = candidate('Phở bò', 96);
  final menu = candidate('Gà nướng da giòn', 95);
  final recipe = candidate('Gà tẩm bột chiên', 94, recipe: true);
  final source = candidate('Gà rán giòn', 96);
  final group = [top, menu, recipe, source];
  test('Same input, different intent. A result is used only once', () {
    final trail = MealTrail(() => start);
    trail.search('GÀ RÁN!!');
    expect(trail.take(group)?.token, source.token);
    expect(trail.take(group), isNull);
    trail.open(source.post, MealGoal.cook);
    expect(trail.take(group)?.token, recipe.token);
    trail.open(source.post, MealGoal.dine);
    expect(trail.take(group)?.token, menu.token);
    trail.open(source.post, MealGoal.saved);
    final suggestion = trail.take(group);
    expect(suggestion?.token, menu.token);
    expect(suggestion?.reason, contains('giòn'));
    expect(group.first, top);
  });
  test(
    'A saved recipe still means cooking, and negated queries give no boost',
    () {
      final trail = MealTrail(() => start);
      trail.open(source.post, MealGoal.cook);
      trail.open(source.post, MealGoal.saved);
      expect(trail.take(group)?.token, recipe.token);
      for (final q in [
        'không ăn gà',
        'dị ứng gà',
        'ăn chay, tránh gà',
        'gà, bỏ giòn',
        'Cá nướng',
      ]) {
        trail.search(q);
        expect(trail.take(group), isNull, reason: q);
      }
    },
  );
  test('Low confidence, weak match and out of budget never override', () {
    final trail = MealTrail(() => start);
    for (final other in [
      candidate('Gà', 90),
      candidate('Gà', 99, evidence: TasteEvidence.limited),
      candidate('Gà', 99, evidence: TasteEvidence.insufficient),
    ]) {
      trail.search('Gà');
      expect(trail.take([top, other]), isNull);
    }
    trail.search('Gà');
    expect(
      trail.take([for (int i = 0; i < 10; i++) candidate('Phở $i', 96), menu]),
      isNull,
    );
  });
  test('Expiry, unsave, off and unrelated search discard signals', () {
    var now = start;
    final trail = MealTrail(() => now);
    trail.open(source.post, MealGoal.saved);
    trail.unsave(source.post.id);
    expect(trail.take(group), isNull);
    trail.search('gà rán');
    now = now.add(const Duration(minutes: 20));
    expect(trail.take(group), isNull);
    trail.search('gà');
    trail.search('0123456789');
    expect(trail.take(group), isNull);
    trail.setEnabled(false);
    trail.open(source.post, MealGoal.dine);
    trail.search('gà rán');
    expect(trail.take(group), isNull);
    trail.setEnabled(true);
    expect(trail.take(group), isNull);
  });
}

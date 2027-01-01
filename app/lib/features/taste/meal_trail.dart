import '../../repositories/content_repository.dart';
import 'taste_models.dart';

/// Ephemeral intent is independent of the saved taste vector. No network,
/// location, account ID, raw query or inferred ratings are kept here.
enum MealGoal { search, cook, dine, saved }

class MealTrail {
  MealTrail(this.clock);
  final DateTime Function() clock;
  bool _enabled = true;
  bool get enabled => _enabled;
  DateTime? _until;
  Set<String> _topic = const {};
  String? _origin;
  MealGoal? _goal;
  static const _lexicon = <String>{
    'gà',
    'bò',
    'vịt',
    'heo',
    'tôm',
    'cá',
    'mực',
    'cua',
    'đậu',
    'trứng',
    'nấm',
    'cơm',
    'cháo',
    'bún',
    'miến',
    'phở',
    'bánh',
    'mì',
    'lẩu',
    'chè',
    'trà',
    'kem',
    'salad',
    'pizza',
    'burger',
    'sushi',
    'đậu hũ',
    'gỏi',
    'sườn',
    'xôi',
    'giòn',
    'nướng',
    'rán',
    'chiên',
    'kho',
    'xào',
    'hấp',
    'cuốn',
    'chay',
    'bơ',
    'cà phê',
  };
  static Set<String> terms(String input) {
    final text =
        ' ${input.toLowerCase().replaceAll(RegExp(r'[^\p{L}\p{M}]+', unicode: true), ' ').trim()} ';
    return {
      for (final w in _lexicon)
        if (text.contains(' $w ')) w,
    };
  }

  void clear() {
    _topic = const {};
    _origin = null;
    _until = null;
    _goal = null;
  }

  void setEnabled(bool next) {
    clear();
    _enabled = next;
  }

  void search(String query) {
    if (!_enabled) return;
    clear();
    // Do not treat a negation, allergy or restriction as a positive signal.
    final normalized = query.toLowerCase().replaceAll(
      RegExp(r'[^\p{L}\p{M}]+', unicode: true),
      ' ',
    );
    if (RegExp(
      r'(^| )(không|ko|k|tránh|kiêng|dị ứng|trừ|bỏ|ghét|chay|ít|bớt|đừng|khỏi|khong|kieng|di ung)( |$)',
    ).hasMatch(normalized)) {
      return;
    }
    final words = terms(query);
    if (words.isEmpty) return;
    _topic = words;
    _goal = MealGoal.search;
    _until = clock().add(const Duration(minutes: 20));
  }

  void open(PostData post, MealGoal goal) {
    if (!_enabled) return;
    final retainGoal =
        goal == MealGoal.saved &&
        active &&
        _origin == post.id &&
        (_goal == MealGoal.cook || _goal == MealGoal.dine);
    _origin = post.id;
    _topic = terms(post.dishName);
    if (!retainGoal) _goal = goal;
    _until = clock().add(const Duration(minutes: 20));
  }

  void unsave(String postId) {
    if (_origin == postId) clear();
  }

  bool get active => _enabled && _until != null && clock().isBefore(_until!);

  /// Only one equivalent alternative per intent. Do not move posts
  /// already on screen. Hard filters are applied upstream by Discovery.
  ({String token, String reason})? take(List<TasteHit> ranked) {
    if (!active) {
      clear();
      return null;
    }
    if (ranked.length < 2) return null;
    final first = ranked.first;
    final top = first.matchScore;
    if (top == null ||
        top < 75 ||
        first.missingAxes.isNotEmpty ||
        first.evidence != TasteEvidence.supported) {
      return null;
    }
    final goal = _goal;
    final words = _topic;
    final origin = _origin;
    clear();
    final baseAxes = first.matchedAxes.toSet();
    int best = 0;
    ({String token, String reason})? choice;
    for (final h in ranked.take(10)) {
      final score = h.matchScore;
      if (score == null ||
          score < 75 ||
          score < top - 5 ||
          h.evidence != TasteEvidence.supported ||
          h.missingAxes.isNotEmpty ||
          !h.matchedAxes.toSet().containsAll(baseAxes) ||
          h.matchedAxes.length != baseAxes.length ||
          h.post.id == origin) {
        continue;
      }
      final overlap = terms(h.post.dishName).intersection(words);
      final recipe = h.post.json['recipe'] is Map;
      final place = h.post.json['restaurant'] is Map;
      final compatible = switch (goal) {
        MealGoal.cook => recipe,
        MealGoal.dine => place,
        _ => true,
      };
      if (!compatible || overlap.isEmpty) continue;
      // A cooking method alone ("kho", "xào") is weak evidence when a
      // specific ingredient was requested. Crunchy texture can bridge dishes.
      const methods = {'nướng', 'rán', 'chiên', 'kho', 'xào', 'hấp', 'cuốn'};
      if (words.difference(methods).isNotEmpty &&
          overlap.difference(methods).isEmpty) {
        continue;
      }
      final priority = overlap.length + (overlap.contains('giòn') ? 2 : 0);
      if (priority <= best) continue;
      final reason = switch (goal) {
        MealGoal.search => 'Thêm một lựa chọn cho món bạn vừa tìm',
        MealGoal.cook => 'Bạn vừa xem cách nấu, thử thêm công thức này nhé',
        MealGoal.dine => 'Thử quán này nếu bạn vẫn đang chọn chỗ ăn',
        MealGoal.saved when overlap.contains('giòn') =>
          'Món này cũng giòn như món bạn vừa lưu',
        _ => 'Món này có điểm chung với món bạn vừa lưu',
      };
      choice = (token: h.token, reason: reason);
      best = priority;
    }
    return choice;
  }
}

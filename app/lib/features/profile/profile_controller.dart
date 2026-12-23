import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart';
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import 'profile_repository.dart';

final class ProfileController extends ChangeNotifier {
  ProfileController(this._repository, {required this.userId, this.ownPosts});
  final ProfileRepository _repository;
  final String userId;
  final Future<Result<Page<ProfilePost>>> Function(PageRequest)? ownPosts;
  Profile? profile;
  List<ProfilePost> posts = [];
  bool loading = false, loadingMore = false, hasMore = false;
  String? cursor;
  AppFailure? failure, postsFailure;
  int _generation = 0;

  Future<void> load() async {
    final generation = ++_generation;
    profile = null;
    loading = true;
    loadingMore = false;
    failure = null;
    postsFailure = null;
    posts = [];
    hasMore = false;
    cursor = null;
    notifyListeners();
    final result = await _repository.profile(userId);
    if (generation != _generation) return;
    switch (result) {
      case Failure<Profile>(:final failure):
        this.failure = failure;
        loading = false;
        notifyListeners();
        if (ownPosts != null) await loadMore(first: true);
      case Success<Profile>(:final value):
        profile = value;
        loading = false;
        notifyListeners();
        await loadMore(first: true);
    }
  }

  Future<void> loadMore({bool first = false}) async {
    if (loadingMore || (!first && (!hasMore || cursor == null))) return;
    final generation = _generation;
    loadingMore = true;
    postsFailure = null;
    notifyListeners();
    final request = first ? PageRequest.first() : PageRequest.next(cursor!);
    final loadOwn = ownPosts;
    final result = await (loadOwn == null
        ? _repository.posts(userId, request)
        : loadOwn(request));
    if (generation != _generation) return;
    loadingMore = false;
    switch (result) {
      case Failure<Page<ProfilePost>>(:final failure):
        postsFailure = failure;
      case Success<Page<ProfilePost>>(:final value):
        posts = [...posts, ...value.items];
        hasMore = value.hasMore;
        cursor = value.nextCursor;
    }
    notifyListeners();
  }

  @override
  void dispose() {
    _generation++;
    super.dispose();
  }
}

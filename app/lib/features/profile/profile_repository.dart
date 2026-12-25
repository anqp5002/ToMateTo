import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart';
import '../../core/result/page_request.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

final class Profile {
  const Profile({
    required this.id,
    this.displayName,
    this.bio,
    this.avatarUrl,
    required this.visibleFields,
    this.postCount,
    this.followerCount,
    this.followingCount,
    this.isFollowing,
  });
  final String id;
  final String? displayName, bio, avatarUrl;
  final List<String> visibleFields;
  final int? postCount, followerCount, followingCount;
  final bool? isFollowing;

  factory Profile.fromJson(JsonMap json) => Profile(
    id: json['id'] as String,
    displayName: json['displayName'] as String?,
    bio: json['bio'] as String?,
    avatarUrl: json['avatarUrl'] as String?,
    visibleFields: (json['visibleFields'] as List<Object?>).cast<String>(),
    postCount: json['postCount'] as int?,
    followerCount: json['followerCount'] as int?,
    followingCount: json['followingCount'] as int?,
    isFollowing: json['isFollowing'] as bool?,
  );
}

final class ProfilePost {
  const ProfilePost({
    required this.id,
    this.caption,
    this.title,
    this.imageUrl,
    required this.likeCount,
    required this.commentCount,
  });
  final String id;
  final String? caption, imageUrl, title;
  final int likeCount, commentCount;
  factory ProfilePost.fromJson(JsonMap json) => ProfilePost(
    id: json['postId'] as String,
    caption: json['captionExcerpt'] as String?,
    imageUrl: json['firstImageUrl'] as String?,
    likeCount: json['likeCount'] as int,
    commentCount: json['commentCount'] as int,
  );
}

final class ProfileRepository {
  const ProfileRepository(this._transport);
  final GraphQLTransport _transport;

  Future<Result<Profile>> profile(String userId) async {
    final response = await _transport.query(
      r'''query Profile($userId: ID!) {
      profile(userId: $userId) { id username displayName bio avatarUrl visibleFields
        postCount followerCount followingCount isFollowing }
    }''',
      variables: {'userId': userId},
    );
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response));
    }
    try {
      return Result.success(
        Profile.fromJson(response.data!['profile']! as JsonMap),
      );
    } on Object {
      return Result.failed(AppFailure(FailureKind.internalError));
    }
  }

  Future<Result<Page<ProfilePost>>> posts(
    String userId,
    PageRequest page,
  ) async {
    final response = await _transport.query(
      r'''query ProfilePosts($userId: ID!, $page: PageInput) {
      profilePosts(userId: $userId, page: $page) { edges { cursor node { postId authorId
        authorDisplayName captionExcerpt firstImageUrl likeCount commentCount likedByMe savedByMe createdAt } }
        pageInfo { endCursor hasNextPage } }
    }''',
      variables: {'userId': userId, 'page': page.toVariables()},
    );
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response));
    }
    try {
      return Result.success(
        Page.fromConnection(
          response.data!['profilePosts']! as JsonMap,
          ProfilePost.fromJson,
        ),
      );
    } on Object {
      return Result.failed(AppFailure(FailureKind.internalError));
    }
  }
}

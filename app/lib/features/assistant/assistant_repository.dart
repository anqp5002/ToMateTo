import '../../core/failure/app_failure.dart';
import '../../core/result/page.dart';
import '../../core/result/result.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

final class AssistantSession {
  const AssistantSession(this.id, this.createdAt, this.lastMessageAt);
  final String id;
  final String createdAt;
  final String? lastMessageAt;
}

final class AssistantMessage {
  const AssistantMessage(
    this.id,
    this.role,
    this.content,
    this.status, {
    this.hasDraft = false,
  });
  final String id;
  final String role;
  final String content;
  final String status;
  final bool hasDraft;
  factory AssistantMessage.fromJson(JsonMap json) => AssistantMessage(
    json['id'] as String,
    json['role'] as String,
    json['content'] as String,
    json['status'] as String,
    hasDraft: json['draft'] is JsonMap,
  );
}

final class AssistantPostDraft {
  const AssistantPostDraft({
    required this.dishName,
    this.caption,
    this.restaurantName,
    this.ingredients = const [],
    this.instructions = const [],
  });

  factory AssistantPostDraft.fromJson(JsonMap data) {
    final recipe = data['recipe'] as JsonMap?;
    return AssistantPostDraft(
      dishName: data['dishName'] as String,
      caption: data['caption'] as String?,
      restaurantName: data['restaurantName'] as String?,
      ingredients:
          (recipe?['ingredients'] as List<Object?>?)?.cast<String>() ??
          const [],
      instructions:
          (recipe?['instructions'] as List<Object?>?)?.cast<String>() ??
          const [],
    );
  }

  final String dishName;
  final String? caption;
  final String? restaurantName;
  final List<String> ingredients;
  final List<String> instructions;
}

final class AssistantReply {
  const AssistantReply(this.sessionId, this.message);
  final String sessionId;
  final AssistantMessage message;
}

final class AssistantRepository {
  const AssistantRepository(this.transport);
  final GraphQLTransport transport;

  Future<Result<Page<AssistantSession>>> sessions(String? after) async {
    final response = await transport.query(
      r'''query Sessions($page: PageInput) { assistantSessions(page: $page) {
        edges { node { id createdAt lastMessageAt } } pageInfo { endCursor hasNextPage }
      } }''',
      variables: {
        'page': {'first': 10, 'after': after},
      },
      auth: AuthMode.required,
    );
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response));
    }
    try {
      return Result.success(
        Page.fromConnection(
          response.data!['assistantSessions'] as JsonMap,
          (node) => AssistantSession(
            node['id'] as String,
            node['createdAt'] as String,
            node['lastMessageAt'] as String?,
          ),
        ),
      );
    } on Object {
      return Result.failed(AppFailure(FailureKind.internalError));
    }
  }

  Future<Result<Page<AssistantMessage>>> history(
    String sessionId,
    String? after,
  ) async {
    final response = await transport.query(
      r'''query History($sessionId: ID, $page: PageInput) {
        assistantHistory(sessionId: $sessionId, page: $page) {
        edges { node { id role content status createdAt draft { dishName } } }
        pageInfo { endCursor hasNextPage }
        }
      }''',
      variables: {
        'sessionId': sessionId,
        'page': {'first': 10, 'after': after},
      },
      auth: AuthMode.required,
    );
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response));
    }
    try {
      return Result.success(
        Page.fromConnection(
          response.data!['assistantHistory'] as JsonMap,
          AssistantMessage.fromJson,
        ),
      );
    } on Object {
      return Result.failed(AppFailure(FailureKind.internalError));
    }
  }

  Future<Result<AssistantReply>> ask(String message, String? sessionId) =>
      _mutation(
        r'''mutation Ask($input: AskAssistantInput!) {
      askAssistant(input: $input) { sessionId message { id role content status draft { dishName } } }
    }''',
        'askAssistant',
        {'message': message, 'sessionId': sessionId},
      );

  Future<Result<AssistantReply>> retry(String messageId) => _mutation(
    r'''mutation Retry($input: AssistantRetryInput!) {
      retryAssistant(input: $input) { sessionId message { id role content status draft { dishName } } }
    }''',
    'retryAssistant',
    {'messageId': messageId},
  );

  Future<Result<AssistantPostDraft>> useDraft(String messageId) async {
    final response = await transport.mutate(
      r'''mutation UseDraft($messageId: ID!) {
        useAssistantDraft(messageId: $messageId) {
          dishName caption restaurantName recipe { ingredients instructions }
        }
      }''',
      variables: {'messageId': messageId},
    );
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response));
    }
    try {
      return Result.success(
        AssistantPostDraft.fromJson(
          response.data!['useAssistantDraft'] as JsonMap,
        ),
      );
    } on TypeError {
      return Result.failed(AppFailure(FailureKind.internalError));
    }
  }

  Future<Result<AssistantReply>> _mutation(
    String query,
    String field,
    JsonMap input,
  ) async {
    final response = await transport.mutate(query, variables: {'input': input});
    if (!response.isSuccess) {
      return Result.failed(AppFailure.fromTransport(response, mutation: true));
    }
    try {
      final result = response.data![field] as JsonMap;
      return Result.success(
        AssistantReply(
          result['sessionId'] as String,
          AssistantMessage.fromJson(result['message'] as JsonMap),
        ),
      );
    } on Object {
      // A malformed success response can still follow a committed mutation.
      return Result.failed(AppFailure(FailureKind.outcomeUnknown));
    }
  }
}

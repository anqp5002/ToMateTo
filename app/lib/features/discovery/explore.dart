import 'package:flutter/material.dart';

import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';
import 'search_repository.dart';
import 'search_screen.dart';

enum Section { trends, places, dish, notifications, assistant }

class Explore extends StatelessWidget {
  const Explore({
    super.key,
    required this.transport,
    required this.loggedIn,
    required this.login,
    this.onOpenPost,
    this.onDraft,
  });
  final GraphQLTransport transport;
  final bool loggedIn;
  final VoidCallback login;
  final ValueChanged<String>? onOpenPost;
  final ValueChanged<JsonMap>? onDraft;

  @override
  Widget build(BuildContext context) {
    Widget tile(
      Section mode,
      String title,
      String hint,
      IconData icon, {
      bool account = false,
    }) {
      final locked = account && !loggedIn;
      return ListTile(
        leading: Icon(icon, color: Theme.of(context).colorScheme.primary),
        title: Text(title),
        subtitle: Text(locked ? 'Đăng nhập để tiếp tục' : hint),
        trailing: Icon(locked ? Icons.lock_outline : Icons.chevron_right),
        onTap: () => locked
            ? login()
            : Navigator.of(context).push(
                MaterialPageRoute<void>(
                  builder: (_) => _Detail(
                    mode: mode,
                    title: title,
                    api: transport,
                    onOpenPost: onOpenPost,
                    onDraft: onDraft,
                  ),
                ),
              ),
      );
    }

    return Scaffold(
      appBar: AppBar(title: const Text('Khám phá')),
      body: ListView(
        children: [
          tile(
            Section.trends,
            'Xu hướng',
            'Các món đang được quan tâm',
            Icons.trending_up,
          ),
          tile(
            Section.places,
            'Quán gần đây',
            'Theo vị trí mặc định tại Hà Nội',
            Icons.place_outlined,
          ),
          tile(
            Section.dish,
            'Hôm nay ăn gì?',
            'Quay ngẫu nhiên một món',
            Icons.casino_outlined,
          ),
          tile(
            Section.assistant,
            'Trợ lý món ăn',
            'Hỏi và xem lại hội thoại',
            Icons.chat_outlined,
            account: true,
          ),
          tile(
            Section.notifications,
            'Thông báo',
            'Kiểm tra số thông báo chưa đọc',
            Icons.notifications_outlined,
            account: true,
          ),
        ],
      ),
    );
  }
}

class _Detail extends StatefulWidget {
  const _Detail({
    required this.mode,
    required this.title,
    required this.api,
    this.onOpenPost,
    this.onDraft,
  });
  final ValueChanged<String>? onOpenPost;
  final ValueChanged<JsonMap>? onDraft;
  final Section mode;
  final String title;
  final GraphQLTransport api;
  @override
  State<_Detail> createState() => _DetailState();
}

class _DetailState extends State<_Detail> {
  final input = TextEditingController();
  String? sid;
  String? error;
  bool loading = false;
  JsonMap data = {};
  bool get chat => widget.mode == Section.assistant;

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    input.dispose();
    super.dispose();
  }

  Future<void> openDraft(String id) async {
    if (loading) return;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final response = await widget.api.mutate(
        r'''mutation UseAssistantDraft($id: ID!){
        useAssistantDraft(messageId:$id){dishName caption restaurantName recipe{ingredients instructions}}
      }''',
        variables: {'id': id},
      );
      if (!mounted) return;
      final draft = response.data?['useAssistantDraft'];
      if (response.isSuccess && draft is JsonMap) {
        widget.onDraft?.call(draft);
      } else {
        error = 'Không mở được bản nháp. Vui lòng thử lại.';
      }
    } finally {
      if (mounted) {
        setState(() {
          loading = false;
        });
      }
    }
  }

  Future<void> load({String? question, String? retryId}) async {
    if (loading) return;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      if (retryId != null) {
        final response = await widget.api.mutate(
          r'''mutation RetryAssistant($id:ID!){
          retryAssistant(input:{messageId:$id}){sessionId message{status content}}
        }''',
          variables: {'id': retryId},
        );
        if (!mounted) return;
        if (!response.isSuccess) {
          error = 'Trợ lý chưa thể trả lời. Vui lòng thử lại sau.';
        }
      }
      if (question != null) {
        final response = await widget.api.mutate(
          r'''mutation AskAssistant($input:AskAssistantInput!){
         askAssistant(input:$input){sessionId message{status content}}
       }''',
          variables: {
            'input': {'message': question, 'sessionId': ?sid},
          },
        );
        if (!mounted) return;
        final reply = response.data?['askAssistant'];
        if (!response.isSuccess || reply is! JsonMap) {
          error =
              'Chưa nhận được trả lời. Hãy kiểm tra lịch sử trước khi gửi lại.';
        } else {
          sid = reply['sessionId'] as String;
          input.clear();
        }
      }
      final query = switch (widget.mode) {
        Section.trends => 'query Trends {trending {state edges{node{name}}}}',
        Section.places => 'query Nearby {nearbyPlaces {usedDefaultLocation places{name distanceMeters}}}',
        Section.dish => 'query PickDish {randomDish {state reason dish{name}}}',
        Section.notifications => 'query Unread {unreadNotificationCount}',
        Section.assistant =>
          sid == null
              ? 'query Conversations {assistantSessions{edges{node{id createdAt}}}}'
              : r'query Conversation($id:ID!){assistantHistory(sessionId:$id){edges{node{id role status content draft{dishName}}}}}',
      };
      final response = await widget.api.query(query, variables: {'id': ?sid});
      if (!mounted) return;
      if (response.isSuccess && response.data != null) {
        data = response.data!;
      } else {
        data = {};
        error ??= 'Chưa tải được dữ liệu. Vui lòng thử lại.';
      }
    } finally {
      if (mounted) {
        setState(() {
          loading = false;
        });
      }
    }
  }

  void select(String? id) {
    sid = id;
    data = {};
    input.clear();
    load();
  }

  Widget dish(String name, String subtitle) => ListTile(
    title: Text(name),
    subtitle: Text(subtitle),
    trailing: const Icon(Icons.search),
    onTap: () => Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => DiscoverySearchScreen(
          repository: DiscoverySearchRepository(widget.api),
          initialQuery: name,
          postsOnly: true,
          onOpenPost: widget.onOpenPost,
        ),
      ),
    ),
  );
  List<Widget> results() {
    if (data.isEmpty) return [];
    final d = data.values.first;
    if (widget.mode == Section.notifications) {
      return [
        ListTile(
          leading: const Icon(Icons.notifications_outlined),
          title: Text(
            d == 0
                ? 'Bạn đã đọc hết thông báo.'
                : 'Bạn có $d thông báo chưa đọc.',
          ),
        ),
      ];
    }
    if (d is! JsonMap) return [];
    if (widget.mode == Section.dish) {
      final item = d['dish'];
      return [
        if (item is JsonMap)
          dish(item['name'] as String, d['reason'] as String? ?? 'Món gợi ý'),
      ];
    }
    if (widget.mode == Section.places) {
      return [
        for (final p in (d['places'] as List).whereType<JsonMap>())
          dish(
            p['name'] as String,
            '${p["distanceMeters"]} m từ vị trí mặc định',
          ),
      ];
    }
    final nodes = (d['edges'] as List)
        .whereType<JsonMap>()
        .map((e) => e['node'])
        .whereType<JsonMap>();
    if (!chat) {
      return [
        for (final n in nodes) dish(n['name'] as String, 'Tìm bài về món này'),
      ];
    }
    if (sid == null) {
      return [
        for (final n in nodes)
          ListTile(
            leading: const Icon(Icons.history),
            title: Text('Hội thoại #${n["id"]}'),
            subtitle: Text('${n["createdAt"]}'),
            onTap: loading ? null : () => select(n['id'] as String),
          ),
      ];
    }
    return [
      for (final n in nodes.toList().reversed)
        ListTile(
          trailing: n['role'] != 'assistant' || n['id'] is! String
              ? null
              : n['status'] == 'FAILED'
              ? IconButton(
                  tooltip: 'Thử lại phản hồi',
                  icon: const Icon(Icons.replay),
                  onPressed: loading
                      ? null
                      : () => load(retryId: n['id'] as String),
                )
              : n['draft'] != null && widget.onDraft != null
              ? IconButton(
                  tooltip: 'Dùng bản nháp',
                  icon: const Icon(Icons.edit_note),
                  onPressed: loading
                      ? null
                      : () => openDraft(n['id'] as String),
                )
              : null,
          title: Text(
            n['role'] == 'user'
                ? 'Bạn'
                : n['status'] == 'FALLBACK'
                ? 'Gợi ý dự phòng'
                : 'Trợ lý',
          ),
          subtitle: Text(
            n['status'] == 'FAILED'
                ? 'Trợ lý chưa trả lời được.'
                : n['content'] as String,
          ),
        ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final items = results();
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        actions: [
          if (chat && sid != null)
            IconButton(
              tooltip: 'Lịch sử',
              onPressed: loading ? null : () => select(null),
              icon: const Icon(Icons.history),
            ),
          IconButton(
            tooltip: 'Tải lại',
            onPressed: loading ? null : () => load(),
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            if (loading) const LinearProgressIndicator(),
            if (error != null)
              ListTile(
                title: Text(error!),
                trailing: TextButton(
                  onPressed: loading ? null : () => load(),
                  child: const Text('Tải lại'),
                ),
              ),
            if (chat)
              Text(
                sid == null
                    ? 'Nhập câu hỏi mới hoặc chọn hội thoại cũ'
                    : 'Hội thoại #$sid',
              ),
            Expanded(
              child: ListView(
                padding: const EdgeInsets.all(12),
                children: [
                  if (items.isEmpty && !loading && error == null)
                    Center(
                      child: Text(
                        chat ? 'Chưa có tin nhắn.' : 'Chưa có dữ liệu phù hợp.',
                      ),
                    ),
                  ...items,
                ],
              ),
            ),
            if (widget.mode == Section.dish)
              FilledButton(
                onPressed: loading ? null : () => load(),
                child: const Text('Chọn món khác'),
              ),
            if (chat)
              Padding(
                padding: const EdgeInsets.all(12),
                child: Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: input,
                        readOnly: loading,
                        decoration: const InputDecoration(
                          hintText: 'Hỏi về món ăn…',
                        ),
                      ),
                    ),
                    IconButton.filled(
                      tooltip: 'Gửi câu hỏi',
                      onPressed: loading
                          ? null
                          : () {
                              final q = input.text.trim();
                              if (q.isNotEmpty) load(question: q);
                            },
                      icon: const Icon(Icons.send),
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

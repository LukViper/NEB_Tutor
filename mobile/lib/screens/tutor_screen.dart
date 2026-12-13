import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../services/app_state.dart';
import '../util/subject_filters.dart';
import '../theme/app_theme.dart';

class TutorScreen extends StatefulWidget {
  const TutorScreen({
    super.key,
    this.subjectId,
    this.chapterId,
    this.topicId,
    this.topicTitle,
    this.initialPrompt,
    this.embedded = false,
  });

  final int? subjectId;
  final int? chapterId;
  final int? topicId;
  final String? topicTitle;
  /// When set, the tutor screen sends this as the student's first message.
  final String? initialPrompt;
  final bool embedded;

  @override
  State<TutorScreen> createState() => _TutorScreenState();
}

class _TutorScreenState extends State<TutorScreen> {
  final _controller = TextEditingController();
  final _scroll = ScrollController();
  final List<_ChatBubble> _messages = [];
  int? _sessionId;
  String? _phase;
  String? _sessionTitle;
  bool _sending = false;
  int? _subjectId;
  int? _chapterId;
  int? _topicId;

  @override
  void initState() {
    super.initState();
    _subjectId = widget.subjectId;
    _chapterId = widget.chapterId;
    _topicId = widget.topicId;
    final dash = context.read<AppState>().dashboard;
    final cont = dash?['continue_learning'] as Map<String, dynamic>?;
    if (cont != null && widget.topicId == null && widget.subjectId == null) {
      _sessionId = cont['id'] as int?;
      _phase = cont['teaching_phase']?.toString();
      _sessionTitle = cont['title']?.toString();
      _subjectId ??= cont['subject_id'] as int?;
      _chapterId ??= cont['chapter_id'] as int?;
      _topicId ??= cont['topic_id'] as int?;
      if (_sessionId != null) {
        _loadHistory(_sessionId!);
      }
    }
    final seed = widget.initialPrompt?.trim();
    if (widget.topicTitle != null) {
      _sessionTitle = widget.topicTitle;
      if (seed == null || seed.isEmpty) {
        _messages.add(
          _ChatBubble(
            role: 'tutor',
            text:
                "I'm your mentor for ${widget.topicTitle}.\n"
                'Ask me anything — definitions, examples, formulas, exam tips. I\'ll explain clearly.',
          ),
        );
      }
    } else if (_subjectId == null) {
      _messages.add(
        _ChatBubble(
          role: 'tutor',
          text:
              "Hi! I'm your Grade 10 mentor. Ask me anything, or pick a subject from Subjects "
              'so I can teach with your textbook open.',
        ),
      );
    }
    if (seed != null && seed.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        _controller.text = seed;
        _send();
      });
    }
  }

  Future<void> _pickSubject() async {
    final state = context.read<AppState>();
    final list = officialSubjects(state.subjects);
    if (list.isEmpty) return;
    final chosen = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      showDragHandle: true,
      builder: (context) {
        return SafeArea(
          child: ListView(
            children: [
              const Padding(
                padding: EdgeInsets.fromLTRB(20, 8, 20, 12),
                child: Text('Tutor subject', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
              ),
              for (final s in list)
                ListTile(
                  title: Text(s['name_en']?.toString() ?? ''),
                  subtitle: Text('${(s['chapters'] as List?)?.length ?? 0} chapters'),
                  onTap: () => Navigator.pop(context, s),
                ),
            ],
          ),
        );
      },
    );
    if (chosen == null) return;
    setState(() {
      _subjectId = chosen['id'] as int?;
      _chapterId = null;
      _topicId = null;
      _sessionId = null;
      _sessionTitle = chosen['name_en']?.toString();
      _messages
        ..clear()
        ..add(
          _ChatBubble(
            role: 'tutor',
            text:
                "I'm mentoring you in ${chosen['name_en']}. Ask about any chapter or idea — "
                "I'll explain it clearly and help you check your understanding.",
          ),
        );
    });
  }

  Future<void> _loadHistory(int sessionId) async {
    try {
      final state = context.read<AppState>();
      final msgs = await state.client.get('/api/tutor/sessions/$sessionId/messages') as List<dynamic>;
      final bubbles = msgs
          .map(
            (m) => _ChatBubble(
              role: m['role']?.toString() ?? 'tutor',
              text: m['content']?.toString() ?? '',
              sources: _parseSources(m['sources_json']),
            ),
          )
          .toList();
      setState(() {
        _messages
          ..clear()
          ..addAll(bubbles);
      });
      await _cacheSessionLocally(sessionId, _sessionTitle, bubbles);
    } catch (_) {
      await _loadLocalCache(sessionId);
    }
  }

  Future<void> _loadLocalCache(int sessionId) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString('tutor_session_$sessionId');
      if (raw == null) return;
      final data = jsonDecode(raw) as Map<String, dynamic>;
      final msgs = (data['messages'] as List<dynamic>? ?? []);
      setState(() {
        _sessionTitle = data['title']?.toString() ?? _sessionTitle;
        _messages
          ..clear()
          ..addAll(
            msgs.map(
              (m) => _ChatBubble(
                role: m['role']?.toString() ?? 'tutor',
                text: m['text']?.toString() ?? '',
                sources: _parseSources(m['sources']),
                refusal: m['refusal'] == true,
              ),
            ),
          );
      });
    } catch (_) {}
  }

  Future<void> _cacheSessionLocally(
    int sessionId,
    String? title,
    List<_ChatBubble> messages,
  ) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final payload = {
        'id': sessionId,
        'title': title ?? 'Tutoring session',
        'updated_at': DateTime.now().toIso8601String(),
        'messages': [
          for (final m in messages)
            {
              'role': m.role,
              'text': m.text,
              'sources': m.sources,
              'refusal': m.refusal,
            },
        ],
      };
      await prefs.setString('tutor_session_$sessionId', jsonEncode(payload));

      final indexRaw = prefs.getString('tutor_session_index');
      final index = <Map<String, dynamic>>[];
      if (indexRaw != null && indexRaw.isNotEmpty) {
        final decoded = jsonDecode(indexRaw);
        if (decoded is List) {
          index.addAll(decoded.map((e) => Map<String, dynamic>.from(e as Map)));
        }
      }
      index.removeWhere((e) => e['id'] == sessionId);
      index.insert(0, {
        'id': sessionId,
        'title': title ?? 'Tutoring session',
        'updated_at': payload['updated_at'],
        'preview': messages.isEmpty
            ? ''
            : messages.last.text.substring(0, messages.last.text.length.clamp(0, 80)),
      });
      if (index.length > 40) {
        index.removeRange(40, index.length);
      }
      await prefs.setString('tutor_session_index', jsonEncode(index));
    } catch (_) {}
  }

  List<Map<String, dynamic>> _parseSources(dynamic raw) {
    if (raw == null) return [];
    try {
      if (raw is String && raw.isNotEmpty) {
        final decoded = jsonDecode(raw);
        if (decoded is List) {
          return decoded.map((e) => Map<String, dynamic>.from(e as Map)).toList();
        }
      }
      if (raw is List) {
        return raw.map((e) => Map<String, dynamic>.from(e as Map)).toList();
      }
    } catch (_) {}
    return [];
  }

  Future<void> _send() async {
    final text = _controller.text.trim();
    if (text.isEmpty || _sending) return;
    setState(() {
      _sending = true;
      _messages.add(_ChatBubble(role: 'student', text: text));
      _controller.clear();
    });
    _scrollToEnd();
    try {
      if (_subjectId == null) {
        setState(() {
          _messages.add(
            _ChatBubble(
              role: 'tutor',
              text: 'Choose a subject first so I can stay inside that textbook.',
              refusal: true,
            ),
          );
          _sending = false;
        });
        await _pickSubject();
        return;
      }
      final state = context.read<AppState>();
      final result = await state.sendTutorMessage(
        message: text,
        sessionId: _sessionId,
        subjectId: _subjectId,
        chapterId: _chapterId,
        topicId: _topicId,
      );
      final sources = ((result['sources'] as List<dynamic>?) ?? [])
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
      final reply = _ChatBubble(
        role: 'tutor',
        text: result['reply']?.toString() ?? '',
        sources: sources,
        refusal: result['refusal'] == true,
      );
      setState(() {
        _sessionId = result['session_id'] as int?;
        _phase = result['teaching_phase']?.toString();
        _messages.add(reply);
        _sessionTitle ??= widget.topicTitle ?? 'Tutoring session';
      });
      if (_sessionId != null) {
        await _cacheSessionLocally(_sessionId!, _sessionTitle, _messages);
      }
    } catch (e) {
      setState(() {
        _messages.add(_ChatBubble(role: 'tutor', text: 'Error: $e', refusal: true));
      });
    } finally {
      setState(() => _sending = false);
      _scrollToEnd();
    }
  }

  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.animateTo(
          _scroll.position.maxScrollExtent + 80,
          duration: const Duration(milliseconds: 250),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _clear() async {
    if (_sessionId == null) {
      setState(() => _messages.clear());
      return;
    }
    final state = context.read<AppState>();
    await state.client.delete('/api/tutor/sessions/$_sessionId/messages');
    setState(() => _messages.clear());
    await _cacheSessionLocally(_sessionId!, _sessionTitle, _messages);
  }

  Future<void> _startNewChat() async {
    setState(() {
      _sessionId = null;
      _phase = null;
      _sessionTitle = _sessionTitle ?? widget.topicTitle ?? 'New chat';
      _messages
        ..clear()
        ..add(
          _ChatBubble(
            role: 'tutor',
            text: _subjectId != null
                ? 'New chat in ${_sessionTitle ?? 'this subject'}. Ask from the textbook chapters — I’ll stay inside this subject.'
                : 'Ask anything — or pick a subject so I can mentor you with the textbook.',
          ),
        );
    });
  }

  Future<void> _openHistory() async {
    final state = context.read<AppState>();
    List<Map<String, dynamic>> sessions = [];
    try {
      final sid = state.student?['id'];
      if (sid != null) {
        final remote = await state.client.get('/api/tutor/sessions/$sid') as List<dynamic>;
        sessions = remote.map((e) => Map<String, dynamic>.from(e as Map)).toList();
      }
    } catch (_) {}

    if (sessions.isEmpty) {
      final prefs = await SharedPreferences.getInstance();
      final indexRaw = prefs.getString('tutor_session_index');
      if (indexRaw != null && indexRaw.isNotEmpty) {
        final decoded = jsonDecode(indexRaw);
        if (decoded is List) {
          sessions = decoded.map((e) => Map<String, dynamic>.from(e as Map)).toList();
        }
      }
    }

    if (!mounted) return;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (context) {
        return SafeArea(
          child: SizedBox(
            height: MediaQuery.of(context).size.height * 0.65,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 4, 12, 8),
                  child: Row(
                    children: [
                      Text(
                        'Saved chats',
                        style: Theme.of(context).textTheme.titleLarge?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                      ),
                      const Spacer(),
                      TextButton.icon(
                        onPressed: () {
                          Navigator.pop(context);
                          _startNewChat();
                        },
                        icon: const Icon(Icons.add),
                        label: const Text('New'),
                      ),
                    ],
                  ),
                ),
                const Divider(height: 1),
                Expanded(
                  child: sessions.isEmpty
                      ? const Center(
                          child: Text('No saved chats yet. Ask the tutor something first.'),
                        )
                      : ListView.separated(
                          itemCount: sessions.length,
                          separatorBuilder: (_, __) => const Divider(height: 1),
                          itemBuilder: (context, index) {
                            final s = sessions[index];
                            final id = s['id'] as int?;
                            final title = s['title']?.toString() ?? 'Tutoring session';
                            final phase = s['teaching_phase']?.toString();
                            final updated = s['last_interaction_at']?.toString() ??
                                s['updated_at']?.toString() ??
                                '';
                            final preview = s['preview']?.toString() ??
                                (s['summary']?.toString() ?? '');
                            return ListTile(
                              leading: Icon(
                                (s['is_active'] == true)
                                    ? Icons.chat_bubble
                                    : Icons.chat_bubble_outline,
                                color: AppTheme.forest,
                              ),
                              title: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis),
                              subtitle: Text(
                                [
                                  if (phase != null && phase.isNotEmpty) 'Phase: $phase',
                                  if (preview.isNotEmpty) preview,
                                  if (updated.isNotEmpty) updated.split('.').first,
                                ].where((e) => e.isNotEmpty).join(' · '),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                              onTap: id == null
                                  ? null
                                  : () async {
                                      Navigator.pop(context);
                                      setState(() {
                                        _sessionId = id;
                                        _sessionTitle = title;
                                        _phase = phase;
                                        _messages.clear();
                                      });
                                      await _loadHistory(id);
                                      _scrollToEnd();
                                    },
                            );
                          },
                        ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final body = Column(
      children: [
        Material(
          color: AppTheme.mist,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
            child: Row(
              children: [
                IconButton(
                  tooltip: 'Chat history',
                  onPressed: _openHistory,
                  icon: const Icon(Icons.history),
                ),
                IconButton(
                  tooltip: 'Choose subject',
                  onPressed: _pickSubject,
                  icon: const Icon(Icons.menu_book_outlined),
                ),
                Expanded(
                  child: Text(
                    _sessionTitle ??
                        (_phase != null ? 'Teaching phase: $_phase' : 'Tutor'),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                ),
                if (_phase != null)
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
                    child: Text(
                      _phase!,
                      style: TextStyle(fontSize: 12, color: AppTheme.mutedText(context)),
                    ),
                  ),
                TextButton(onPressed: _startNewChat, child: const Text('New')),
                TextButton(onPressed: _clear, child: const Text('Clear')),
              ],
            ),
          ),
        ),
        Expanded(
          child: ListView.builder(
            controller: _scroll,
            padding: const EdgeInsets.all(16),
            itemCount: _messages.length + (_sending ? 1 : 0),
            itemBuilder: (context, index) {
              if (_sending && index == _messages.length) {
                return const Padding(
                  padding: EdgeInsets.all(12),
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: Text('Tutor is thinking…'),
                  ),
                );
              }
              final m = _messages[index];
              final mine = m.role == 'student';
              final cs = Theme.of(context).colorScheme;
              final bubble = mine
                  ? cs.primary
                  : (m.refusal ? cs.errorContainer : cs.surfaceContainerHighest);
              final onBubble = mine
                  ? cs.onPrimary
                  : (m.refusal ? cs.onErrorContainer : cs.onSurface);
              return Align(
                alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
                child: Container(
                  margin: const EdgeInsets.only(bottom: 10),
                  padding: const EdgeInsets.all(14),
                  constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.86),
                  decoration: BoxDecoration(
                    color: bubble,
                    borderRadius: BorderRadius.circular(16),
                    border: mine ? null : Border.all(color: cs.outlineVariant),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        m.text,
                        style: TextStyle(color: onBubble, height: 1.4),
                      ),
                      if (m.sources.isNotEmpty) ...[
                        const SizedBox(height: 10),
                        Text(
                          'Sources',
                          style: TextStyle(
                            fontWeight: FontWeight.w700,
                            color: onBubble,
                          ),
                        ),
                        for (final s in m.sources)
                          Text(
                            '• ${s['book_title'] ?? 'Material'}${s['page_number'] != null ? ', p.${s['page_number']}' : ''}',
                            style: TextStyle(
                              fontSize: 12,
                              color: onBubble.withValues(alpha: 0.78),
                            ),
                          ),
                      ],
                    ],
                  ),
                ),
              );
            },
          ),
        ),
        SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _controller,
                    minLines: 1,
                    maxLines: 4,
                    decoration: const InputDecoration(
                      hintText: 'Ask about a Grade 10 topic…',
                    ),
                    onSubmitted: (_) => _send(),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton.filled(
                  onPressed: _sending ? null : _send,
                  icon: const Icon(Icons.send),
                ),
              ],
            ),
          ),
        ),
      ],
    );

    if (widget.embedded) return body;
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.topicTitle ?? 'Tutor'),
        actions: [
          IconButton(
            tooltip: 'Chat history',
            onPressed: _openHistory,
            icon: const Icon(Icons.history),
          ),
        ],
      ),
      body: body,
    );
  }
}

class _ChatBubble {
  _ChatBubble({
    required this.role,
    required this.text,
    this.sources = const [],
    this.refusal = false,
  });

  final String role;
  final String text;
  final List<Map<String, dynamic>> sources;
  final bool refusal;
}

import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../theme/app_theme.dart';

class TutorScreen extends StatefulWidget {
  const TutorScreen({
    super.key,
    this.subjectId,
    this.chapterId,
    this.topicId,
    this.topicTitle,
    this.embedded = false,
  });

  final int? subjectId;
  final int? chapterId;
  final int? topicId;
  final String? topicTitle;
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
  bool _sending = false;

  @override
  void initState() {
    super.initState();
    final dash = context.read<AppState>().dashboard;
    final cont = dash?['continue_learning'] as Map<String, dynamic>?;
    if (cont != null && widget.topicId == null) {
      _sessionId = cont['id'] as int?;
      _phase = cont['teaching_phase']?.toString();
      _loadHistory(_sessionId!);
    }
    if (widget.topicTitle != null) {
      _messages.add(
        _ChatBubble(
          role: 'tutor',
          text:
              'We will study: ${widget.topicTitle}.\nAsk what confuses you, or say "explain this topic". '
              'I teach only from approved Grade 10 materials.',
        ),
      );
    }
  }

  Future<void> _loadHistory(int sessionId) async {
    try {
      final state = context.read<AppState>();
      final msgs = await state.client.get('/api/tutor/sessions/$sessionId/messages') as List<dynamic>;
      setState(() {
        _messages
          ..clear()
          ..addAll(
            msgs.map(
              (m) => _ChatBubble(
                role: m['role']?.toString() ?? 'tutor',
                text: m['content']?.toString() ?? '',
                sources: _parseSources(m['sources_json']),
              ),
            ),
          );
      });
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
      final state = context.read<AppState>();
      final dash = state.dashboard;
      final cont = dash?['continue_learning'] as Map<String, dynamic>?;
      final int? resumeSessionId =
          widget.topicId == null ? (cont?['id'] as int?) : null;
      final result = await state.sendTutorMessage(
        message: text,
        sessionId: _sessionId ?? resumeSessionId,
        subjectId: widget.subjectId ?? (cont?['subject_id'] as int?),
        chapterId: widget.chapterId ?? (cont?['chapter_id'] as int?),
        topicId: widget.topicId ?? (cont?['topic_id'] as int?),
      );
      final sources = ((result['sources'] as List<dynamic>?) ?? [])
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
      setState(() {
        _sessionId = result['session_id'] as int?;
        _phase = result['teaching_phase']?.toString();
        _messages.add(
          _ChatBubble(
            role: 'tutor',
            text: result['reply']?.toString() ?? '',
            sources: sources,
            refusal: result['refusal'] == true,
          ),
        );
      });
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
  }

  @override
  Widget build(BuildContext context) {
    final body = Column(
      children: [
        if (_phase != null)
          Material(
            color: AppTheme.mist,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Row(
                children: [
                  const Icon(Icons.school_outlined, size: 18),
                  const SizedBox(width: 8),
                  Text('Teaching phase: $_phase'),
                  const Spacer(),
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
              return Align(
                alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
                child: Container(
                  margin: const EdgeInsets.only(bottom: 10),
                  padding: const EdgeInsets.all(14),
                  constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.86),
                  decoration: BoxDecoration(
                    color: mine
                        ? AppTheme.forest
                        : (m.refusal ? Colors.orange.shade50 : Colors.white),
                    borderRadius: BorderRadius.circular(16),
                    border: mine ? null : Border.all(color: Colors.black12),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        m.text,
                        style: TextStyle(color: mine ? Colors.white : Colors.black87, height: 1.4),
                      ),
                      if (m.sources.isNotEmpty) ...[
                        const SizedBox(height: 10),
                        Text(
                          'Sources',
                          style: TextStyle(
                            fontWeight: FontWeight.w700,
                            color: mine ? Colors.white70 : AppTheme.forest,
                          ),
                        ),
                        for (final s in m.sources)
                          Text(
                            '• ${s['book_title'] ?? 'Material'}${s['page_number'] != null ? ', p.${s['page_number']}' : ''}',
                            style: TextStyle(
                              fontSize: 12,
                              color: mine ? Colors.white70 : Colors.black54,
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
      appBar: AppBar(title: Text(widget.topicTitle ?? 'Tutor')),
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

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../theme/app_theme.dart';

class NotesScreen extends StatefulWidget {
  const NotesScreen({
    super.key,
    this.chapterId,
    this.topicId,
    this.title,
  });

  final int? chapterId;
  final int? topicId;
  final String? title;

  @override
  State<NotesScreen> createState() => _NotesScreenState();
}

class _NotesScreenState extends State<NotesScreen> {
  Map<String, dynamic>? _notes;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final client = context.read<AppState>().client;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final path = widget.topicId != null
          ? '/api/topics/${widget.topicId}/notes'
          : '/api/chapters/${widget.chapterId}/notes';
      final data = await client.get(path) as Map<String, dynamic>;
      if (!mounted) return;
      setState(() {
        _notes = data;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final title = widget.title ?? _notes?['topic_title']?.toString() ?? 'Revision notes';
    return Scaffold(
      appBar: AppBar(title: Text(title)),
      body: _buildBody(context),
    );
  }

  Widget _buildBody(BuildContext context) {
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(_error!, textAlign: TextAlign.center),
              const SizedBox(height: 12),
              FilledButton(onPressed: _load, child: const Text('Retry')),
            ],
          ),
        ),
      );
    }
    final n = _notes!;
    final heading = n['chapter_title']?.toString() ?? widget.title ?? 'Revision notes';
    final topics = (n['important_topics'] as List<dynamic>? ?? []).cast<dynamic>();
    final points = (n['important_points'] as List<dynamic>? ?? []).cast<dynamic>();
    final formulas = (n['formulas'] as List<dynamic>? ?? []).cast<dynamic>();
    final questions = (n['questions'] as List<dynamic>? ?? []).cast<dynamic>();
    final empty = n['empty_reason']?.toString();
    final muted = AppTheme.mutedText(context);

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 28),
      children: [
        Text(
          heading,
          style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 6),
        Text(
          n['from_question_bank'] == true
              ? 'SEE revision pack from the Grade 10 question bank'
              : 'Revision pack',
          style: TextStyle(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w600),
        ),
        if ((n['exam_shape']?.toString() ?? '').isNotEmpty) ...[
          const SizedBox(height: 10),
          Text(n['exam_shape'].toString(), style: TextStyle(color: muted, height: 1.35)),
        ],
        if (empty != null && empty.isNotEmpty && points.isEmpty && questions.isEmpty) ...[
          const SizedBox(height: 16),
          Text(empty),
        ],
        if (topics.isNotEmpty)
          _Section(
            heading: 'Important topics',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final t in topics)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 6),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('•  ', style: TextStyle(color: Theme.of(context).colorScheme.primary)),
                        Expanded(child: Text(t.toString())),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        if (points.isNotEmpty)
          _Section(
            heading: 'Must-know points',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (var i = 0; i < points.length; i++)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Text('${i + 1}. ${points[i]}', style: const TextStyle(height: 1.4)),
                  ),
              ],
            ),
          ),
        if (formulas.isNotEmpty)
          _Section(
            heading: 'Formulas & key relations',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final f in formulas)
                  Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(bottom: 8),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: Theme.of(context).colorScheme.surfaceContainerHighest.withValues(alpha: 0.45),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(f.toString(), style: const TextStyle(fontWeight: FontWeight.w600, height: 1.35)),
                  ),
              ],
            ),
          ),
        if (questions.isNotEmpty)
          _Section(
            heading: 'Questions and answers',
            child: Column(
              children: [
                for (var i = 0; i < questions.length; i++)
                  _QACard(index: i + 1, item: questions[i] as Map<String, dynamic>),
              ],
            ),
          ),
        const SizedBox(height: 8),
        Text(
          n['source']?.toString() ?? '',
          style: TextStyle(color: muted, fontSize: 12, height: 1.35),
        ),
      ],
    );
  }
}

class _Section extends StatelessWidget {
  const _Section({required this.heading, required this.child});
  final String heading;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(heading, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
              const SizedBox(height: 10),
              child,
            ],
          ),
        ),
      ),
    );
  }
}

class _QACard extends StatelessWidget {
  const _QACard({required this.index, required this.item});
  final int index;
  final Map<String, dynamic> item;

  @override
  Widget build(BuildContext context) {
    final marks = item['marks'];
    final answer = item['answer']?.toString() ?? '';
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Q$index  [${marks is num ? (marks % 1 == 0 ? marks.toInt() : marks) : marks}]',
            style: TextStyle(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Text(item['question']?.toString() ?? '', style: const TextStyle(fontWeight: FontWeight.w600, height: 1.35)),
          if (answer.isNotEmpty) ...[
            const SizedBox(height: 8),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: Theme.of(context).colorScheme.surfaceContainerHighest.withValues(alpha: 0.4),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text('A: $answer', style: const TextStyle(height: 1.4)),
            ),
          ],
        ],
      ),
    );
  }
}

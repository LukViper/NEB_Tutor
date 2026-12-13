import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../util/subject_filters.dart';
import '../theme/app_theme.dart';

class PracticeScreen extends StatefulWidget {
  const PracticeScreen({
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
  State<PracticeScreen> createState() => _PracticeScreenState();
}

class _PracticeScreenState extends State<PracticeScreen> {
  Map<String, dynamic>? _assessment;
  int _index = 0;
  final _answer = TextEditingController();
  Map<String, dynamic>? _evaluation;
  bool _loading = false;
  String? _error;

  int? _subjectId;
  int? _chapterId;
  int? _topicId;
  String? _title;

  @override
  void initState() {
    super.initState();
    _subjectId = widget.subjectId;
    _chapterId = widget.chapterId;
    _topicId = widget.topicId;
    _title = widget.topicTitle;
  }

  List<dynamic> get _questions => (_assessment?['questions'] as List<dynamic>? ?? []);

  List<Map<String, dynamic>> _officialSubjects(AppState state) =>
      officialSubjects(state.subjects);

  Future<void> _pickChapter() async {
    final state = context.read<AppState>();
    final subjects = _officialSubjects(state);
    if (subjects.isEmpty) {
      setState(() => _error = 'No subjects loaded yet.');
      return;
    }

    Map<String, dynamic>? subject = subjects.firstWhere(
      (s) => s['id'] == _subjectId,
      orElse: () => subjects.first,
    );

    final chosen = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (context) {
        return SafeArea(
          child: SizedBox(
            height: MediaQuery.of(context).size.height * 0.72,
            child: ListView(
              children: [
                const Padding(
                  padding: EdgeInsets.fromLTRB(20, 8, 20, 12),
                  child: Text(
                    'Practice from a chapter',
                    style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
                  ),
                ),
                for (final s in subjects) ...[
                  Padding(
                    padding: const EdgeInsets.fromLTRB(20, 12, 20, 4),
                    child: Text(
                      s['name_en']?.toString() ?? '',
                      style: const TextStyle(fontWeight: FontWeight.w700, color: AppTheme.forest),
                    ),
                  ),
                  for (final ch in (s['chapters'] as List<dynamic>? ?? []))
                    ListTile(
                      title: Text('Ch ${(ch as Map)['number']}: ${ch['title_en']}'),
                      subtitle: Text(
                        ((ch['topics'] as List?)?.isNotEmpty == true)
                            ? ((ch['topics'] as List).first as Map)['textbook_page_refs']?.toString() ??
                                'Textbook chapter'
                            : 'Textbook chapter',
                      ),
                      onTap: () => Navigator.pop(context, {
                        'subject': s,
                        'chapter': ch,
                      }),
                    ),
                ],
              ],
            ),
          ),
        );
      },
    );

    if (chosen == null) return;
    final s = chosen['subject'] as Map<String, dynamic>;
    final ch = chosen['chapter'] as Map<String, dynamic>;
    final topics = (ch['topics'] as List<dynamic>? ?? []);
    setState(() {
      _subjectId = s['id'] as int?;
      _chapterId = ch['id'] as int?;
      _topicId = topics.isNotEmpty ? (topics.first as Map)['id'] as int? : null;
      _title = 'Ch ${ch['number']}: ${ch['title_en']}';
      _assessment = null;
      _error = null;
    });
  }

  Future<void> _start() async {
    if (_chapterId == null && _topicId == null) {
      await _pickChapter();
      if (_chapterId == null && _topicId == null) {
        setState(() => _error = 'Pick a chapter to generate textbook practice questions.');
        return;
      }
    }
    setState(() {
      _loading = true;
      _error = null;
      _evaluation = null;
      _index = 0;
    });
    try {
      final assessment = await context.read<AppState>().startAssessment(
            topicId: _topicId,
            chapterId: _chapterId,
            subjectId: _subjectId,
            title: _title,
          );
      setState(() => _assessment = assessment);
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      setState(() => _loading = false);
    }
  }

  Future<void> _submit() async {
    if (_questions.isEmpty) return;
    final q = _questions[_index] as Map<String, dynamic>;
    setState(() => _loading = true);
    try {
      final ev = await context.read<AppState>().submitAnswer(q['id'] as int, _answer.text.trim());
      setState(() => _evaluation = ev);
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      setState(() => _loading = false);
    }
  }

  Future<void> _next() async {
    _answer.clear();
    _evaluation = null;
    if (_index + 1 >= _questions.length) {
      setState(() => _loading = true);
      try {
        final done = await context.read<AppState>().completeAssessment(_assessment!['id'] as int);
        if (!mounted) return;
        await showDialog<void>(
          context: context,
          builder: (_) => AlertDialog(
            title: const Text('Assessment complete'),
            content: Text(
              'Estimated score: ${done['estimated_score']} / ${done['max_score']}\n\n'
              'This is practice feedback only — not an official NEB mark.',
            ),
            actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('OK'))],
          ),
        );
        setState(() {
          _assessment = done;
          _index = 0;
        });
      } catch (e) {
        setState(() => _error = e.toString());
      } finally {
        setState(() => _loading = false);
      }
      return;
    }
    setState(() => _index += 1);
  }

  @override
  Widget build(BuildContext context) {
    final body = _buildBody(context);
    if (widget.embedded) return body;
    return Scaffold(
      appBar: AppBar(title: Text(_title ?? widget.topicTitle ?? 'Practice')),
      body: body,
    );
  }

  Widget _buildBody(BuildContext context) {
    if (_assessment == null) {
      return Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              _title ?? 'Chapter practice',
              style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Questions are generated from the selected chapter’s textbook content '
              '(1 easy, 2 medium, 3 hard). Scores are estimated practice feedback only.',
            ),
            const SizedBox(height: 16),
            if (_chapterId == null && _topicId == null)
              OutlinedButton.icon(
                onPressed: _loading ? null : _pickChapter,
                icon: const Icon(Icons.menu_book_outlined),
                label: const Text('Choose chapter'),
              )
            else
              Text('Selected: ${_title ?? 'Chapter'}', style: const TextStyle(fontWeight: FontWeight.w600)),
            const SizedBox(height: 12),
            if (_error != null) Text(_error!, style: const TextStyle(color: Colors.red)),
            FilledButton(
              onPressed: _loading ? null : _start,
              child: _loading
                  ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Text('Start chapter practice'),
            ),
            if (_chapterId != null || _topicId != null) ...[
              const SizedBox(height: 8),
              TextButton(onPressed: _loading ? null : _pickChapter, child: const Text('Change chapter')),
            ],
          ],
        ),
      );
    }

    if (_questions.isEmpty) {
      return const Center(child: Text('No questions generated.'));
    }

    final q = _questions[_index] as Map<String, dynamic>;
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text(
          'Question ${_index + 1} of ${_questions.length}',
          style: TextStyle(color: Theme.of(context).colorScheme.primary),
        ),
        const SizedBox(height: 6),
        Text(
          q['prompt']?.toString() ?? '',
          style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 6),
        Text('Difficulty: ${q['difficulty']} · Max marks: ${q['max_marks']} (estimated)'),
        const SizedBox(height: 16),
        TextField(
          controller: _answer,
          minLines: 4,
          maxLines: 8,
          enabled: _evaluation == null,
          decoration: const InputDecoration(hintText: 'Write your answer…'),
        ),
        const SizedBox(height: 12),
        if (_evaluation == null)
          FilledButton(onPressed: _loading ? null : _submit, child: const Text('Submit answer'))
        else ...[
          Card(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Estimated: ${_evaluation!['estimated_score']} / ${_evaluation!['max_marks']}',
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 18),
                  ),
                  const SizedBox(height: 6),
                  Text(_evaluation!['disclaimer']?.toString() ?? ''),
                  const SizedBox(height: 10),
                  _bullets('Correct', _evaluation!['correct_points']),
                  _bullets('Missing', _evaluation!['missing_points']),
                  _bullets('Incorrect', _evaluation!['incorrect_statements']),
                  _bullets('Improve', _evaluation!['improvements']),
                  if (_evaluation!['model_answer'] != null) ...[
                    const SizedBox(height: 8),
                    const Text('Model answer', style: TextStyle(fontWeight: FontWeight.w700)),
                    Text(_evaluation!['model_answer'].toString(), style: const TextStyle(height: 1.4)),
                    if (_evaluation!['model_answer_rationale'] != null)
                      Text(
                        _evaluation!['model_answer_rationale'].toString(),
                        style: TextStyle(
                          color: AppTheme.mutedText(context),
                          height: 1.4,
                        ),
                      ),
                  ],
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: _next,
            child: Text(_index + 1 >= _questions.length ? 'Finish assessment' : 'Next question'),
          ),
        ],
      ],
    );
  }

  Widget _bullets(String title, dynamic items) {
    final list = (items as List<dynamic>? ?? []);
    if (list.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
          for (final i in list) Text('• $i'),
        ],
      ),
    );
  }
}

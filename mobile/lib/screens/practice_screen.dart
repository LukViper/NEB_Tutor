import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../theme/app_theme.dart';

class PracticeScreen extends StatefulWidget {
  const PracticeScreen({super.key, this.topicId, this.topicTitle, this.embedded = false});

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

  List<dynamic> get _questions => (_assessment?['questions'] as List<dynamic>? ?? []);

  Future<void> _start() async {
    final topicId = widget.topicId;
    if (topicId == null) {
      setState(() => _error = 'Pick a topic from Subjects to start practice.');
      return;
    }
    setState(() {
      _loading = true;
      _error = null;
      _evaluation = null;
      _index = 0;
    });
    try {
      final assessment = await context.read<AppState>().startAssessment(topicId);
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
      appBar: AppBar(title: Text(widget.topicTitle ?? 'Practice')),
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
              widget.topicTitle ?? 'Topic practice',
              style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Default assessment: 1 easy, 2 medium, 3 hard questions. '
              'Answer before solutions are shown. Scores are estimated for practice only.',
            ),
            const SizedBox(height: 16),
            if (_error != null) Text(_error!, style: const TextStyle(color: Colors.red)),
            FilledButton(
              onPressed: _loading ? null : _start,
              child: _loading ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Text('Start 6-question practice'),
            ),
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
        Text('Question ${_index + 1} of ${_questions.length}', style: const TextStyle(color: AppTheme.leaf)),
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
                    Text(_evaluation!['model_answer'].toString()),
                    if (_evaluation!['model_answer_rationale'] != null)
                      Text(
                        _evaluation!['model_answer_rationale'].toString(),
                        style: const TextStyle(color: Colors.black54),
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

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../theme/app_theme.dart';
import 'tutor_screen.dart';

class NotesScreen extends StatefulWidget {
  const NotesScreen({
    super.key,
    this.subjectId,
    this.chapterId,
    this.topicId,
    this.title,
  });

  final int? subjectId;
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
  String? _loadedLanguage;

  bool get _ne {
    final fromApi = _notes?['language']?.toString();
    if (fromApi != null && fromApi.startsWith('ne')) return true;
    return context.read<AppState>().language.startsWith('ne');
  }

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final state = context.read<AppState>();
    final client = state.client;
    final lang = state.language;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final path = widget.topicId != null
          ? '/api/topics/${widget.topicId}/notes'
          : '/api/chapters/${widget.chapterId}/notes';
      final data = await client.get(path, query: {'language': lang}) as Map<String, dynamic>;
      if (!mounted) return;
      setState(() {
        _notes = data;
        _loadedLanguage = lang;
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

  void _askTutor(String prompt) {
    final n = _notes;
    if (n == null || prompt.trim().isEmpty) return;
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => TutorScreen(
          subjectId: (n['subject_id'] as int?) ?? widget.subjectId,
          chapterId: (n['chapter_id'] as int?) ?? widget.chapterId,
          topicId: (n['topic_id'] as int?) ?? widget.topicId,
          topicTitle: n['topic_title']?.toString() ?? widget.title,
          initialPrompt: prompt,
        ),
      ),
    );
  }

  String _marksLabel(dynamic marks) {
    if (marks is num) {
      return marks % 1 == 0 ? '${marks.toInt()}' : '$marks';
    }
    return marks?.toString() ?? '';
  }

  String _t(String en, String ne) => _ne ? ne : en;

  @override
  Widget build(BuildContext context) {
    final lang = context.watch<AppState>().language;
    if (_loadedLanguage != null && _loadedLanguage != lang && !_loading) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _load();
      });
    }
    final title = widget.title ??
        _notes?['topic_title']?.toString() ??
        _t('Revision notes', 'पुनरावृत्ति नोट');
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
              FilledButton(onPressed: _load, child: Text(_t('Retry', 'फेरि प्रयास'))),
            ],
          ),
        ),
      );
    }
    final n = _notes!;
    final heading = n['chapter_title']?.toString() ?? widget.title ?? _t('Revision notes', 'पुनरावृत्ति नोट');
    final topics = (n['important_topics'] as List<dynamic>? ?? []);
    final pointCards = (n['point_cards'] as List<dynamic>? ?? []);
    final points = (n['important_points'] as List<dynamic>? ?? []);
    final formulas = (n['formulas'] as List<dynamic>? ?? []);
    final qTypes = (n['question_types'] as List<dynamic>? ?? []);
    final questions = (n['questions'] as List<dynamic>? ?? []);
    final workflow = n['solution_workflow'] as Map<String, dynamic>?;
    final hints = (n['tutor_hints'] as Map?)?.cast<String, dynamic>() ?? {};
    final empty = n['empty_reason']?.toString();
    final muted = AppTheme.mutedText(context);
    final topicMarks = n['topic_marks'];
    final paperTotal = n['paper_total'];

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
              ? _t(
                  'SEE revision coach · question bank + exam grid',
                  'SEE पुनरावृत्ति कोच · प्रश्न बैंक + परीक्षा ग्रिड',
                )
              : _t('SEE revision coach', 'SEE पुनरावृत्ति कोच'),
          style: TextStyle(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w600),
        ),
        if (topicMarks != null) ...[
          const SizedBox(height: 8),
          Text(
            _t(
              'About $topicMarks / ${paperTotal ?? 75} marks on the written paper for this area',
              'यो क्षेत्रको लिखित पत्रमा करिब $topicMarks / ${paperTotal ?? 75} अंक',
            ),
            style: TextStyle(color: muted, fontWeight: FontWeight.w600),
          ),
        ],
        if ((n['exam_shape']?.toString() ?? '').isNotEmpty) ...[
          const SizedBox(height: 8),
          Text(n['exam_shape'].toString(), style: TextStyle(color: muted, height: 1.35)),
        ],
        const SizedBox(height: 12),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            if ((hints['ask_topic']?.toString() ?? '').isNotEmpty)
              FilledButton.tonalIcon(
                onPressed: () => _askTutor(hints['ask_topic'].toString()),
                icon: const Icon(Icons.chat_bubble_outline, size: 18),
                label: Text(_t('Ask tutor: teach this topic', 'ट्युटरलाई सोध्नुहोस्: यो विषय सिकाउनुहोस्')),
              ),
            if ((hints['ask_workflow']?.toString() ?? '').isNotEmpty)
              OutlinedButton.icon(
                onPressed: () => _askTutor(hints['ask_workflow'].toString()),
                icon: const Icon(Icons.route, size: 18),
                label: Text(_t('Ask tutor: full-mark method', 'ट्युटरलाई सोध्नुहोस्: पूर्ण अंक विधि')),
              ),
          ],
        ),
        if (empty != null && empty.isNotEmpty && points.isEmpty && questions.isEmpty) ...[
          const SizedBox(height: 16),
          Text(empty),
        ],
        if (qTypes.isNotEmpty)
          _Section(
            heading: _t('What can be asked (by marks)', 'के सोधिन सक्छ (अंकअनुसार)'),
            child: Column(
              children: [
                for (final raw in qTypes)
                  _QuestionTypeCard(
                    item: Map<String, dynamic>.from(raw as Map),
                    onAsk: _askTutor,
                    chapterTitle: heading,
                    nepali: _ne,
                  ),
              ],
            ),
          ),
        if (workflow != null)
          _Section(
            heading: workflow['title']?.toString() ?? _t('Solution workflow', 'समाधान लेख्ने क्रम'),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (var i = 0; i < ((workflow['steps'] as List?)?.length ?? 0); i++)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Text('${i + 1}. ${(workflow['steps'] as List)[i]}', style: const TextStyle(height: 1.4)),
                  ),
                if (((workflow['lose_marks'] as List?) ?? []).isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    _t('Where students lose marks', 'विद्यार्थीले कहाँ अंक गुमाउँछन्'),
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  for (final tip in (workflow['lose_marks'] as List))
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Icon(Icons.warning_amber_rounded, size: 16, color: Theme.of(context).colorScheme.error),
                          const SizedBox(width: 6),
                          Expanded(child: Text(tip.toString(), style: const TextStyle(height: 1.35))),
                        ],
                      ),
                    ),
                ],
                const SizedBox(height: 8),
                TextButton.icon(
                  onPressed: () => _askTutor(
                    hints['ask_workflow']?.toString() ??
                        (_ne
                            ? '$heading को पूर्ण अंक आउने चरणबद्ध विधि र अंक गुम्ने ठाउँ देखाउनुहोस्।'
                            : 'Show the step-by-step full-mark workflow for $heading and common mark losses.'),
                  ),
                  icon: const Icon(Icons.school_outlined, size: 18),
                  label: Text(_t('Ask tutor to walk this workflow', 'ट्युटरलाई यो क्रम हिँडाउन भन्नुहोस्')),
                ),
              ],
            ),
          ),
        if (topics.isNotEmpty)
          _Section(
            heading: _t('Important topics', 'महत्वपूर्ण विषयहरू'),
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
        if (pointCards.isNotEmpty || points.isNotEmpty)
          _Section(
            heading: _t('Must-know points', 'जान्नुपर्ने बुँदा'),
            child: Column(
              children: [
                if (pointCards.isNotEmpty)
                  for (var i = 0; i < pointCards.length; i++)
                    _PointCard(
                      index: i + 1,
                      item: Map<String, dynamic>.from(pointCards[i] as Map),
                      onAsk: _askTutor,
                      nepali: _ne,
                    )
                else
                  for (var i = 0; i < points.length; i++)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('${i + 1}. ${points[i]}', style: const TextStyle(height: 1.4)),
                          TextButton(
                            onPressed: () => _askTutor(
                              _ne
                                  ? '$heading मा यो बुँदाको अर्थ र अंक आउने लेखाइ कसरी हुन्छ?\n\n${points[i]}'
                                  : 'In $heading, what does this point mean and how do I write it for marks?\n\n${points[i]}',
                            ),
                            child: Text(_t('Ask tutor', 'ट्युटरलाई सोध्नुहोस्')),
                          ),
                        ],
                      ),
                    ),
              ],
            ),
          ),
        if (formulas.isNotEmpty)
          _Section(
            heading: _t('Formulas & key relations', 'सूत्र र मुख्य सम्बन्ध'),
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
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(f.toString(), style: const TextStyle(fontWeight: FontWeight.w600, height: 1.35)),
                        Align(
                          alignment: Alignment.centerRight,
                          child: TextButton(
                            onPressed: () => _askTutor(
                              _ne
                                  ? '$heading मा यो सूत्र बुझाउनुहोस् र पूर्ण अंक आउने उदाहरण देखाउनुहोस्:\n\n$f'
                                  : 'In $heading, explain this formula and show a full-mark worked example:\n\n$f',
                            ),
                            child: Text(_t('Ask tutor', 'ट्युटरलाई सोध्नुहोस्')),
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        if (questions.isNotEmpty)
          _Section(
            heading: _t('Practice Q&A — how to solve', 'अभ्यास प्रश्नोत्तर — कसरी हल गर्ने'),
            child: Column(
              children: [
                for (var i = 0; i < questions.length; i++)
                  _QACard(
                    index: i + 1,
                    item: Map<String, dynamic>.from(questions[i] as Map),
                    marksLabel: _marksLabel,
                    onAsk: _askTutor,
                    nepali: _ne,
                  ),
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

class _QuestionTypeCard extends StatelessWidget {
  const _QuestionTypeCard({
    required this.item,
    required this.onAsk,
    required this.chapterTitle,
    required this.nepali,
  });

  final Map<String, dynamic> item;
  final void Function(String prompt) onAsk;
  final String chapterTitle;
  final bool nepali;

  @override
  Widget build(BuildContext context) {
    final how = (item['how_to_solve'] as List<dynamic>? ?? []);
    final lose = (item['lose_marks'] as List<dynamic>? ?? []);
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: Theme.of(context).colorScheme.outlineVariant),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            item['label']?.toString() ?? '[${item['marks']} marks]',
            style: TextStyle(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Text(item['could_ask']?.toString() ?? '', style: const TextStyle(height: 1.35)),
          if (how.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(nepali ? 'कसरी हल गर्ने' : 'How to solve', style: const TextStyle(fontWeight: FontWeight.w700)),
            for (var i = 0; i < how.length; i++)
              Text('${i + 1}. ${how[i]}', style: const TextStyle(height: 1.35)),
          ],
          if (lose.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              nepali ? 'अंक गुम्ने अवस्था…' : 'Lose marks if…',
              style: TextStyle(color: Theme.of(context).colorScheme.error, fontWeight: FontWeight.w700),
            ),
            for (final tip in lose) Text('• $tip', style: const TextStyle(height: 1.35)),
          ],
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(
              onPressed: () => onAsk(
                nepali
                    ? '$chapterTitle का लागि ${item['label']} पूर्ण अंक आउने उत्तर कसरी लेख्ने हो '
                        'उदाहरणसहित देखाउनुहोस्। विद्यार्थीले कहाँ अंक गुमाउँछन् भन्नुहोस्।'
                    : 'For $chapterTitle, explain how to write a full-mark ${item['label']} answer. '
                        'Show a short example and where students lose marks.',
              ),
              child: Text(nepali ? 'यस प्रकारबारे ट्युटरलाई सोध्नुहोस्' : 'Ask tutor about this type'),
            ),
          ),
        ],
      ),
    );
  }
}

class _PointCard extends StatelessWidget {
  const _PointCard({
    required this.index,
    required this.item,
    required this.onAsk,
    required this.nepali,
  });
  final int index;
  final Map<String, dynamic> item;
  final void Function(String prompt) onAsk;
  final bool nepali;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('$index. ${item['text']}', style: const TextStyle(height: 1.4)),
          const SizedBox(height: 4),
          Wrap(
            spacing: 4,
            children: [
              TextButton(
                onPressed: () => onAsk(item['ask_meaning']?.toString() ?? item['text'].toString()),
                child: Text(nepali ? 'यसको अर्थ के हो?' : 'What does this mean?'),
              ),
              TextButton(
                onPressed: () => onAsk(item['ask_how_to_write']?.toString() ?? item['text'].toString()),
                child: Text(nepali ? 'कसरी लेख्ने?' : 'How to write it'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _QACard extends StatelessWidget {
  const _QACard({
    required this.index,
    required this.item,
    required this.marksLabel,
    required this.onAsk,
    required this.nepali,
  });

  final int index;
  final Map<String, dynamic> item;
  final String Function(dynamic marks) marksLabel;
  final void Function(String prompt) onAsk;
  final bool nepali;

  @override
  Widget build(BuildContext context) {
    final answer = item['answer']?.toString() ?? '';
    final how = (item['how_to_solve'] as List<dynamic>? ?? []);
    final lose = (item['lose_marks'] as List<dynamic>? ?? []);
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Q$index  [${marksLabel(item['marks'])}]'
            '${item['type_label'] != null ? ' · ${item['type_label']}' : ''}',
            style: TextStyle(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Text(item['question']?.toString() ?? '', style: const TextStyle(fontWeight: FontWeight.w600, height: 1.35)),
          if (how.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(nepali ? 'कसरी हल गर्ने' : 'How to solve', style: const TextStyle(fontWeight: FontWeight.w700)),
            for (var i = 0; i < how.length; i++)
              Text('${i + 1}. ${how[i]}', style: const TextStyle(height: 1.35)),
          ],
          if (lose.isNotEmpty) ...[
            const SizedBox(height: 6),
            for (final tip in lose)
              Text('⚠ $tip', style: TextStyle(color: Theme.of(context).colorScheme.error, height: 1.3)),
          ],
          if (answer.isNotEmpty) ...[
            const SizedBox(height: 8),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: Theme.of(context).colorScheme.surfaceContainerHighest.withValues(alpha: 0.4),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text('${nepali ? 'उत्तर' : 'A'}: $answer', style: const TextStyle(height: 1.4)),
            ),
          ],
          Align(
            alignment: Alignment.centerRight,
            child: TextButton.icon(
              onPressed: () => onAsk(
                item['ask_tutor_prompt']?.toString() ??
                    (nepali
                        ? 'यो SEE प्रश्न चरणबद्ध हल गर्नुहोस्:\n${item['question']}'
                        : 'Explain how to solve this SEE question step by step:\n${item['question']}'),
              ),
              icon: const Icon(Icons.chat_bubble_outline, size: 16),
              label: Text(nepali ? 'ट्युटरलाई हल गर्न भन्नुहोस्' : 'Ask tutor to solve this'),
            ),
          ),
        ],
      ),
    );
  }
}

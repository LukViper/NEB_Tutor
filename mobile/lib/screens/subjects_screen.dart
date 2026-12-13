import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../util/subject_filters.dart';
import '../theme/app_theme.dart';
import 'notes_screen.dart';
import 'practice_screen.dart';
import 'tutor_screen.dart';

class SubjectsScreen extends StatelessWidget {
  const SubjectsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    if (state.loading && state.subjects.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }
    if (state.subjects.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(state.error ?? 'No subjects yet. Seed sample data or import a textbook.'),
        ),
      );
    }

    final list = officialSubjects(state.subjects);

    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
      itemCount: list.length,
      itemBuilder: (context, index) {
        final subject = list[index];
        final chapters = (subject['chapters'] as List<dynamic>? ?? []);
        return Card(
          margin: const EdgeInsets.only(bottom: 12),
          child: ExpansionTile(
            title: Text(subject['name_en']?.toString() ?? '', style: const TextStyle(fontWeight: FontWeight.w700)),
            subtitle: Text(subject['name_ne']?.toString() ?? subject['code']?.toString() ?? ''),
            children: [
              ListTile(
                contentPadding: const EdgeInsets.symmetric(horizontal: 20),
                leading: const Icon(Icons.chat_bubble_outline),
                title: const Text('Chat with tutor (this subject only)'),
                onTap: () {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => TutorScreen(
                        subjectId: subject['id'] as int,
                        topicTitle: subject['name_en']?.toString(),
                      ),
                    ),
                  );
                },
              ),
              for (final ch in chapters)
                _ChapterTile(subject: subject, chapter: ch as Map<String, dynamic>),
              if (chapters.isEmpty)
                const ListTile(
                  title: Text('No chapters yet'),
                  subtitle: Text('Import a verified textbook to populate content.'),
                ),
            ],
          ),
        );
      },
    );
  }
}

class _ChapterTile extends StatelessWidget {
  const _ChapterTile({required this.subject, required this.chapter});
  final Map<String, dynamic> subject;
  final Map<String, dynamic> chapter;

  Color _statusColor(String? status) {
    switch (status) {
      case 'verified':
        return AppTheme.forest;
      case 'pending':
        return AppTheme.clay;
      default:
        return Colors.grey;
    }
  }

  @override
  Widget build(BuildContext context) {
    final topics = (chapter['topics'] as List<dynamic>? ?? []);
    final firstTopic = topics.isNotEmpty ? topics.first as Map<String, dynamic> : null;
    final pageRefs = firstTopic?['textbook_page_refs']?.toString();
    return ExpansionTile(
      tilePadding: const EdgeInsets.symmetric(horizontal: 20),
      title: Text('Ch ${chapter['number']}: ${chapter['title_en']}'),
      subtitle: Text(
        [
          if (pageRefs != null && pageRefs.isNotEmpty) pageRefs,
          '${topics.length} topic(s)',
        ].join(' · '),
      ),
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
          child: Row(
            children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () {
                    Navigator.of(context).push(
                      MaterialPageRoute(
                        builder: (_) => TutorScreen(
                          subjectId: subject['id'] as int,
                          chapterId: chapter['id'] as int,
                          topicId: firstTopic?['id'] as int?,
                          topicTitle: 'Ch ${chapter['number']}: ${chapter['title_en']}',
                        ),
                      ),
                    );
                  },
                  icon: const Icon(Icons.school_outlined, size: 18),
                  label: const Text('Tutor'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: FilledButton.icon(
                  onPressed: () {
                    Navigator.of(context).push(
                      MaterialPageRoute(
                        builder: (_) => PracticeScreen(
                          subjectId: subject['id'] as int,
                          chapterId: chapter['id'] as int,
                          topicId: firstTopic?['id'] as int?,
                          topicTitle: 'Ch ${chapter['number']}: ${chapter['title_en']}',
                        ),
                      ),
                    );
                  },
                  icon: const Icon(Icons.quiz_outlined, size: 18),
                  label: const Text('Practice'),
                ),
              ),
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
          child: SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              onPressed: () {
                Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => NotesScreen(
                      subjectId: subject['id'] as int,
                      chapterId: chapter['id'] as int,
                      topicId: firstTopic?['id'] as int?,
                      title: 'Ch ${chapter['number']}: ${chapter['title_en']}',
                    ),
                  ),
                );
              },
              icon: const Icon(Icons.sticky_note_2_outlined, size: 18),
              label: const Text('Notes — revise this topic'),
            ),
          ),
        ),
        for (final t in topics)
          ListTile(
            contentPadding: const EdgeInsets.symmetric(horizontal: 28),
            title: Text((t as Map)['title_en']?.toString() ?? ''),
            subtitle: Text('Content: ${t['content_status']} · ${t['textbook_page_refs'] ?? 'no page refs'}'),
            leading: Icon(Icons.circle, size: 12, color: _statusColor(t['content_status']?.toString())),
            trailing: PopupMenuButton<String>(
              onSelected: (value) {
                if (value == 'tutor') {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => TutorScreen(
                        subjectId: subject['id'] as int,
                        chapterId: chapter['id'] as int,
                        topicId: t['id'] as int,
                        topicTitle: t['title_en']?.toString(),
                      ),
                    ),
                  );
                } else if (value == 'practice') {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => PracticeScreen(
                        subjectId: subject['id'] as int,
                        chapterId: chapter['id'] as int,
                        topicId: t['id'] as int,
                        topicTitle: t['title_en']?.toString(),
                      ),
                    ),
                  );
                } else if (value == 'notes') {
                  Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => NotesScreen(
                        subjectId: subject['id'] as int,
                        chapterId: chapter['id'] as int,
                        topicId: t['id'] as int,
                        title: t['title_en']?.toString(),
                      ),
                    ),
                  );
                }
              },
              itemBuilder: (_) => const [
                PopupMenuItem(value: 'notes', child: Text('Revision notes')),
                PopupMenuItem(value: 'tutor', child: Text('Open tutor')),
                PopupMenuItem(value: 'practice', child: Text('Practice assessment')),
              ],
            ),
          ),
      ],
    );
  }
}

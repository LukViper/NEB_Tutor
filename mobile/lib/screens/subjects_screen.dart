import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../theme/app_theme.dart';
import 'tutor_screen.dart';
import 'practice_screen.dart';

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

    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
      itemCount: state.subjects.length,
      itemBuilder: (context, index) {
        final subject = state.subjects[index] as Map<String, dynamic>;
        final chapters = (subject['chapters'] as List<dynamic>? ?? []);
        return Card(
          margin: const EdgeInsets.only(bottom: 12),
          child: ExpansionTile(
            title: Text(subject['name_en']?.toString() ?? '', style: const TextStyle(fontWeight: FontWeight.w700)),
            subtitle: Text(subject['name_ne']?.toString() ?? subject['code']?.toString() ?? ''),
            children: [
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
    return ExpansionTile(
      tilePadding: const EdgeInsets.symmetric(horizontal: 20),
      title: Text('Ch ${chapter['number']}: ${chapter['title_en']}'),
      children: [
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
                      builder: (_) => PracticeScreen(topicId: t['id'] as int, topicTitle: t['title_en']?.toString()),
                    ),
                  );
                }
              },
              itemBuilder: (_) => const [
                PopupMenuItem(value: 'tutor', child: Text('Open tutor')),
                PopupMenuItem(value: 'practice', child: Text('Practice assessment')),
              ],
            ),
          ),
      ],
    );
  }
}

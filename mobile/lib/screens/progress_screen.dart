import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../theme/app_theme.dart';

class ProgressScreen extends StatefulWidget {
  const ProgressScreen({super.key});

  @override
  State<ProgressScreen> createState() => _ProgressScreenState();
}

class _ProgressScreenState extends State<ProgressScreen> {
  List<dynamic> _progress = [];
  List<dynamic> _assessments = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final state = context.read<AppState>();
    if (state.student == null) {
      setState(() => _loading = false);
      return;
    }
    try {
      final id = state.student!['id'];
      final progress = await state.client.get('/api/progress/$id') as List<dynamic>;
      final assessments = await state.client.get('/api/assessments/student/$id') as List<dynamic>;
      setState(() {
        _progress = progress;
        _assessments = assessments;
      });
    } catch (_) {
    } finally {
      setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final dash = context.watch<AppState>().dashboard;
    if (_loading) return const Center(child: CircularProgressIndicator());

    return RefreshIndicator(
      onRefresh: () async {
        await context.read<AppState>().refreshAll();
        await _load();
      },
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Text('Learning progress', style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
          const SizedBox(height: 12),
          if (dash != null)
            Card(
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Subject completion', style: TextStyle(fontWeight: FontWeight.w700)),
                    const SizedBox(height: 8),
                    for (final s in (dash['subjects'] as List<dynamic>? ?? []))
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(s['name_en']?.toString() ?? ''),
                            const SizedBox(height: 4),
                            LinearProgressIndicator(
                              value: ((s['completion_pct'] as num?)?.toDouble() ?? 0) / 100,
                              minHeight: 8,
                              borderRadius: BorderRadius.circular(8),
                              color: AppTheme.forest,
                              backgroundColor: AppTheme.mist,
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
            ),
          const SizedBox(height: 12),
          const Text('Topic status', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
          if (_progress.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 12),
              child: Text('No topic progress yet. Completion requires demonstrated understanding.'),
            ),
          for (final p in _progress)
            Card(
              child: ListTile(
                title: Text('Topic #${p['topic_id']} · ${p['status']}'),
                subtitle: Text(
                  'Understanding ${p['understanding_score']}% · Attempts ${p['attempts']}\n'
                  '${p['next_recommended_activity'] ?? ''}',
                ),
                isThreeLine: true,
              ),
            ),
          const SizedBox(height: 12),
          const Text('Assessment history', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
          for (final a in _assessments)
            Card(
              child: ListTile(
                title: Text(a['title']?.toString() ?? 'Assessment'),
                subtitle: Text(
                  'Estimated ${a['estimated_score'] ?? '-'} / ${a['max_score'] ?? '-'} · ${a['status']}',
                ),
              ),
            ),
        ],
      ),
    );
  }
}

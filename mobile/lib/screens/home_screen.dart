import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../services/app_update.dart';
import '../util/subject_filters.dart';
import '../theme/app_theme.dart';
import '../widgets/update_prompt.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.onOpenTutor, required this.onOpenSubjects});

  final VoidCallback onOpenTutor;
  final VoidCallback onOpenSubjects;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  AppUpdateInfo? _update;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _checkUpdate());
  }

  Future<void> _checkUpdate() async {
    final info = await loadAppUpdate(context);
    if (mounted) setState(() => _update = info);
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    final dash = state.dashboard;
    final name = state.student?['name'] ?? 'Student';

    if (state.loading && dash == null) {
      return const Center(child: CircularProgressIndicator());
    }

    return RefreshIndicator(
      onRefresh: () async {
        await state.refreshAll();
        await _checkUpdate();
      },
      child: ListView(
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 28),
        children: [
          Text(
            'Namaste, $name',
            style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Text(
            'Your NEB Grade 10 personal tutor',
            style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                  color: Theme.of(context).colorScheme.primary,
                ),
          ),
          const SizedBox(height: 16),
          if (_update != null && _update!.available) ...[
            UpdateAvailableBanner(info: _update!),
            const SizedBox(height: 16),
          ] else ...[
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () async {
                  await _checkUpdate();
                  final info = _update;
                  if (!context.mounted) return;
                  if (info != null && info.available) {
                    await showAppUpdateDialog(context, info);
                  } else {
                    await openLandingPage(info?.landingUrl ?? 'https://neb-tutor.vercel.app/#download');
                  }
                },
                icon: const Icon(Icons.system_update_alt, size: 18),
                label: const Text('Check for app update'),
              ),
            ),
            const SizedBox(height: 8),
          ],
          _AiBanner(connected: dash?['ai_connected'] == true, model: dash?['ai_model'] as String?),
          const SizedBox(height: 16),
          if (state.error != null)
            Card(
              color: Theme.of(context).colorScheme.errorContainer,
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Text(
                  'Backend unreachable.\n${state.error}\n\nYou can still open Settings to set the API URL. '
                  'Saved progress lives on the backend SQLite database.',
                  style: TextStyle(color: Theme.of(context).colorScheme.onErrorContainer),
                ),
              ),
            ),
          if (dash != null) ...[
            _SectionCard(
              title: 'Continue learning',
              child: dash['continue_learning'] == null
                  ? const Text('No active session yet. Pick a subject to begin.')
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          dash['continue_learning']['title']?.toString() ?? 'Resume topic',
                          style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
                        ),
                        const SizedBox(height: 6),
                        Text('Phase: ${dash['continue_learning']['teaching_phase']}'),
                        const SizedBox(height: 12),
                        FilledButton(onPressed: widget.onOpenTutor, child: const Text('Resume tutor')),
                      ],
                    ),
            ),
            _SectionCard(
              title: 'Today’s recommendation',
              child: Text(dash['daily_recommendation']?.toString() ?? 'Study a weak topic.'),
            ),
            _SectionCard(
              title: 'Subject progress',
              child: Column(
                children: [
                  for (final s in officialSubjects(dash['subjects'] as List<dynamic>? ?? []))
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text(s['name_en']?.toString() ?? ''),
                      subtitle: Text('${s['topic_count']} topics · ${s['completion_pct']}% complete'),
                      trailing: SizedBox(
                        width: 42,
                        height: 42,
                        child: CircularProgressIndicator(
                          value: ((s['completion_pct'] as num?)?.toDouble() ?? 0) / 100,
                          strokeWidth: 5,
                        ),
                      ),
                      onTap: widget.onOpenSubjects,
                    ),
                ],
              ),
            ),
            _SectionCard(
              title: 'Weak topics',
              child: (dash['weak_topics'] as List<dynamic>?)?.isEmpty ?? true
                  ? const Text('No weak topics tracked yet.')
                  : Column(
                      children: [
                        for (final w in dash['weak_topics'] as List<dynamic>)
                          ListTile(
                            contentPadding: EdgeInsets.zero,
                            leading: const Icon(Icons.flag_outlined, color: AppTheme.clay),
                            title: Text('Topic #${w['topic_id']} · ${w['status']}'),
                            subtitle: Text(w['weaknesses']?.toString() ?? w['next_recommended_activity']?.toString() ?? ''),
                          ),
                      ],
                    ),
            ),
            _SectionCard(
              title: 'Recent assessment scores',
              child: (dash['recent_scores'] as List<dynamic>?)?.isEmpty ?? true
                  ? const Text('No assessments completed yet.')
                  : Column(
                      children: [
                        for (final r in dash['recent_scores'] as List<dynamic>)
                          ListTile(
                            contentPadding: EdgeInsets.zero,
                            title: Text(r['title']?.toString() ?? 'Assessment'),
                            trailing: Text(
                              '${r['estimated_score'] ?? '-'} / ${r['max_score'] ?? '-'}',
                              style: const TextStyle(fontWeight: FontWeight.w700),
                            ),
                            subtitle: const Text('Estimated practice score (not official NEB)'),
                          ),
                      ],
                    ),
            ),
          ],
        ],
      ),
    );
  }
}

class _AiBanner extends StatelessWidget {
  const _AiBanner({required this.connected, this.model});
  final bool connected;
  final String? model;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: connected
              ? [AppTheme.forest, AppTheme.leaf]
              : [const Color(0xFF5C5C5C), const Color(0xFF3A3A3A)],
        ),
        borderRadius: BorderRadius.circular(16),
      ),
      child: Row(
        children: [
          Icon(connected ? Icons.memory : Icons.cloud_off, color: Colors.white),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              connected
                  ? 'AI connected · ${model ?? 'local model'}\nCurriculum-grounded tutoring available'
                  : 'AI offline · Browse textbooks & review saved progress\nSet NVIDIA_API_KEY on the backend for interactive tutoring',
              style: const TextStyle(color: Colors.white, height: 1.35),
            ),
          ),
        ],
      ),
    );
  }
}

class _SectionCard extends StatelessWidget {
  const _SectionCard({required this.title, required this.child});
  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
              const SizedBox(height: 10),
              child,
            ],
          ),
        ),
      ),
    );
  }
}

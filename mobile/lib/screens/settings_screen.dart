import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../config/app_config.dart';
import '../services/app_state.dart';
import '../services/app_update.dart';
import '../theme/app_theme.dart';
import '../widgets/update_prompt.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _api = TextEditingController();
  Map<String, dynamic>? _ai;
  List<dynamic> _docs = [];
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    final state = context.read<AppState>();
    _api.text = state.customApiBase ?? AppConfig.apiBaseUrl;
    _refreshMeta();
  }

  Future<void> _refreshMeta() async {
    final state = context.read<AppState>();
    try {
      final ai = await state.aiStatus();
      final docs = await state.listDocuments();
      setState(() {
        _ai = ai;
        _docs = docs;
      });
    } catch (e) {
      setState(() => _ai = {'connected': false, 'detail': e.toString()});
    }
  }

  Future<void> _importPdf() async {
    final result = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: const ['pdf', 'txt'],
    );
    if (result == null || result.files.single.path == null) return;
    final file = result.files.single;
    final titleController = TextEditingController(text: file.name);
    final bookController = TextEditingController();
    final editionController = TextEditingController();
    final yearController = TextEditingController();
    final sourceController = TextEditingController(text: 'CDC / teacher approved');
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Import curriculum document'),
        content: SingleChildScrollView(
          child: Column(
            children: [
              TextField(controller: titleController, decoration: const InputDecoration(labelText: 'Title')),
              TextField(controller: bookController, decoration: const InputDecoration(labelText: 'Book title')),
              TextField(controller: editionController, decoration: const InputDecoration(labelText: 'Edition')),
              TextField(controller: yearController, decoration: const InputDecoration(labelText: 'Publication year'), keyboardType: TextInputType.number),
              TextField(controller: sourceController, decoration: const InputDecoration(labelText: 'Source')),
              const SizedBox(height: 8),
              const Text(
                'Store edition, year, subject, and source for every import. '
                'Only verified documents are used as educational evidence.',
                style: TextStyle(fontSize: 12),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Import')),
        ],
      ),
    );
    if (ok != true) return;

    setState(() => _loading = true);
    try {
      final state = context.read<AppState>();
      final subjects = state.subjects;
      final science = subjects.cast<Map<String, dynamic>?>().firstWhere(
            (s) => s?['code']?.toString().contains('SCI') == true,
            orElse: () => subjects.isNotEmpty ? subjects.first as Map<String, dynamic> : null,
          );
      await state.importDocument(
        filePath: file.path!,
        filename: file.name,
        title: titleController.text.trim(),
        subjectId: science?['id'] as int?,
        bookTitle: bookController.text.trim().isEmpty ? null : bookController.text.trim(),
        edition: editionController.text.trim().isEmpty ? null : editionController.text.trim(),
        publicationYear: int.tryParse(yearController.text.trim()),
        source: sourceController.text.trim(),
        verify: false,
      );
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Imported (pending verification). Approve it below.')),
      );
      await state.refreshAll();
      await _refreshMeta();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Import failed: $e')));
    } finally {
      setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text('Settings', style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 16),
        if (state.student != null)
          Card(
            child: ListTile(
              leading: const Icon(Icons.person_outline),
              title: Text(state.student!['name']?.toString() ?? 'Student'),
              subtitle: Text('@${state.student!['username'] ?? '—'} · Grade ${state.student!['grade'] ?? '10'}'),
            ),
          ),
        const SizedBox(height: 8),
        SwitchListTile(
          title: const Text('Dark theme'),
          value: state.darkMode,
          onChanged: state.setDarkMode,
        ),
        ListTile(
          title: const Text('Preferred language'),
          subtitle: Text(state.language == 'ne' ? 'Nepali' : 'English'),
          trailing: DropdownButton<String>(
            value: state.language,
            items: const [
              DropdownMenuItem(value: 'en', child: Text('English')),
              DropdownMenuItem(value: 'ne', child: Text('Nepali')),
            ],
            onChanged: (v) {
              if (v != null) state.setLanguage(v);
            },
          ),
        ),
        const Divider(),
        ListTile(
          leading: const Icon(Icons.system_update_alt),
          title: const Text('App updates'),
          subtitle: FutureBuilder<String>(
            future: installedAppVersion(),
            builder: (context, snap) => Text('Installed v${snap.data ?? '…'}'),
          ),
          trailing: const Icon(Icons.open_in_new),
          onTap: () async {
            final info = await loadAppUpdate(context);
            if (!mounted) return;
            if (info != null && info.available) {
              await showAppUpdateDialog(context, info);
            } else {
              ScaffoldMessenger.of(context).showSnackBar(
                SnackBar(
                  content: Text(
                    info == null
                        ? 'Could not check for updates.'
                        : 'You are on the latest version (v${info.currentVersion}).',
                  ),
                  action: SnackBarAction(
                    label: 'Download page',
                    onPressed: () => openLandingPage(
                      info?.landingUrl ?? AppConfig.landingPageUrl,
                    ),
                  ),
                ),
              );
            }
          },
        ),
        const Divider(),
        const Text('AI service', style: TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        Text(
          _ai == null
              ? 'Checking…'
              : (_ai!['connected'] == true
                  ? 'Connected · ${_ai!['model']}\n${_ai!['detail'] ?? ''}'
                  : 'Disconnected · ${_ai!['detail'] ?? 'Set NVIDIA_API_KEY for Nemotron'}'),
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _api,
          decoration: const InputDecoration(
            labelText: 'Backend API base URL',
            helperText: 'Emulator default: http://10.0.2.2:8000 · Device: http://<laptop-ip>:8000',
          ),
        ),
        const SizedBox(height: 8),
        FilledButton(
          onPressed: () async {
            await state.setApiBase(_api.text);
            await _refreshMeta();
          },
          child: const Text('Save API URL & reconnect'),
        ),
        const Divider(height: 32),
        const Text('Curriculum documents', style: TextStyle(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        FilledButton.icon(
          onPressed: _loading ? null : _importPdf,
          icon: const Icon(Icons.upload_file),
          label: const Text('Import textbook / notes'),
        ),
        const SizedBox(height: 8),
        for (final d in _docs)
          Card(
            child: ListTile(
              title: Text(d['title']?.toString() ?? ''),
              subtitle: Text(
                '${d['book_title'] ?? ''} · ${d['edition'] ?? ''} · ${d['publication_year'] ?? ''}\n'
                'Status: ${d['verification_status']} · sample=${d['is_sample']}',
              ),
              isThreeLine: true,
              trailing: d['verification_status'] == 'verified'
                  ? const Icon(Icons.verified, color: Colors.green)
                  : TextButton(
                      onPressed: () async {
                        await state.verifyDocument(d['id'] as int);
                        await _refreshMeta();
                      },
                      child: const Text('Verify'),
                    ),
            ),
          ),
        const Divider(height: 32),
        const Text('Data', style: TextStyle(fontWeight: FontWeight.w700)),
        ListTile(
          title: const Text('Backup database'),
          subtitle: const Text('Creates a SQLite backup on the backend host'),
          trailing: const Icon(Icons.backup_outlined),
          onTap: () async {
            try {
              final backup = await state.createBackup();
              if (!mounted) return;
              ScaffoldMessenger.of(context).showSnackBar(
                SnackBar(content: Text('Backup: ${backup['backup_path']}')),
              );
            } catch (e) {
              if (!mounted) return;
              ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e')));
            }
          },
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: () async {
            final ok = await showDialog<bool>(
              context: context,
              builder: (_) => AlertDialog(
                title: const Text('Sign out?'),
                content: const Text('You will need your username and password to sign back in.'),
                actions: [
                  TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
                  FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Sign out')),
                ],
              ),
            );
            if (ok == true) await state.logout();
          },
          icon: const Icon(Icons.logout),
          label: const Text('Sign out'),
        ),
        const SizedBox(height: 12),
        Text(
          'When AI is offline, imported textbooks and saved progress remain available through the backend.',
          style: TextStyle(color: AppTheme.mutedText(context)),
        ),
      ],
    );
  }
}

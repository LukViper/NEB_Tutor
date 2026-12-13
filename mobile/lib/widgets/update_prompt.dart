import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../services/app_update.dart';

Future<AppUpdateInfo?> loadAppUpdate(BuildContext context) {
  final state = context.read<AppState>();
  return fetchAppUpdate(apiBase: state.client.baseUrl);
}

Future<void> promptAppUpdateIfNeeded(BuildContext context, {bool force = false}) async {
  final info = await loadAppUpdate(context);
  if (info == null || !info.available) return;
  if (!force && await wasUpdateDismissed(info.latestVersion)) return;
  if (!context.mounted) return;
  await showAppUpdateDialog(context, info);
}

Future<void> showAppUpdateDialog(BuildContext context, AppUpdateInfo info) async {
  final nepali = context.read<AppState>().language == 'ne';
  await showDialog<void>(
    context: context,
    builder: (ctx) {
      return AlertDialog(
        title: Text(nepali ? 'एप अपडेट उपलब्ध छ' : 'Update the app'),
        content: Text(
          nepali
              ? 'नयाँ संस्करण ${info.latestVersion} उपलब्ध छ (अहिले ${info.currentVersion})। '
                  'डाउनलोड पृष्ठ खोल्नुहोस् र नयाँ APK इन्स्टल गर्नुहोस्।'
              : 'Version ${info.latestVersion} is available (you have ${info.currentVersion}). '
                  'Open the download page and install the new APK.',
        ),
        actions: [
          TextButton(
            onPressed: () async {
              await dismissUpdate(info.latestVersion);
              if (ctx.mounted) Navigator.pop(ctx);
            },
            child: Text(nepali ? 'पछि' : 'Later'),
          ),
          FilledButton(
            onPressed: () async {
              await openLandingPage(info.landingUrl);
              if (ctx.mounted) Navigator.pop(ctx);
            },
            child: Text(nepali ? 'अपडेट गर्नुहोस्' : 'Update'),
          ),
        ],
      );
    },
  );
}

class UpdateAvailableBanner extends StatelessWidget {
  const UpdateAvailableBanner({super.key, required this.info});

  final AppUpdateInfo info;

  @override
  Widget build(BuildContext context) {
    final nepali = context.watch<AppState>().language == 'ne';
    final cs = Theme.of(context).colorScheme;
    return Card(
      color: cs.primaryContainer,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 12, 8, 12),
        child: Row(
          children: [
            Icon(Icons.system_update_alt, color: cs.onPrimaryContainer),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                nepali
                    ? 'नयाँ एप ${info.latestVersion} उपलब्ध छ'
                    : 'App update ${info.latestVersion} is available',
                style: TextStyle(color: cs.onPrimaryContainer, fontWeight: FontWeight.w600),
              ),
            ),
            TextButton(
              onPressed: () => openLandingPage(info.landingUrl),
              child: Text(nepali ? 'अपडेट' : 'Update'),
            ),
          ],
        ),
      ),
    );
  }
}

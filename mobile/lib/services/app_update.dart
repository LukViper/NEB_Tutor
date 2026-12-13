import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher/url_launcher.dart';

import '../config/app_config.dart';

class AppUpdateInfo {
  const AppUpdateInfo({
    required this.currentVersion,
    required this.latestVersion,
    required this.landingUrl,
    this.notes,
  });

  final String currentVersion;
  final String latestVersion;
  final String landingUrl;
  final String? notes;

  bool get available => isNewer(latestVersion, currentVersion);
}

bool isNewer(String latest, String current) {
  final a = _parts(latest);
  final b = _parts(current);
  final n = a.length > b.length ? a.length : b.length;
  for (var i = 0; i < n; i++) {
    final av = i < a.length ? a[i] : 0;
    final bv = i < b.length ? b[i] : 0;
    if (av != bv) return av > bv;
  }
  return false;
}

List<int> _parts(String version) {
  return version
      .split(RegExp(r'[^0-9]+'))
      .where((p) => p.isNotEmpty)
      .map(int.parse)
      .toList();
}

Future<String> installedAppVersion() async {
  try {
    final info = await PackageInfo.fromPlatform();
    if (info.version.trim().isNotEmpty) return info.version.trim();
  } catch (_) {}
  return '1.0.4';
}

Future<AppUpdateInfo?> fetchAppUpdate({String? apiBase}) async {
  final current = await installedAppVersion();
  final bases = <String>[
    if (apiBase != null && apiBase.trim().isNotEmpty) apiBase.trim().replaceAll(RegExp(r'/$'), ''),
    AppConfig.apiBaseUrl.replaceAll(RegExp(r'/$'), ''),
  ];

  for (final base in bases.toSet()) {
    try {
      final resp = await http.get(Uri.parse('$base/api/app-update')).timeout(const Duration(seconds: 12));
      if (resp.statusCode != 200) continue;
      final data = jsonDecode(resp.body);
      if (data is! Map) continue;
      final latest = data['latest_version']?.toString().trim();
      if (latest == null || latest.isEmpty) continue;
      return AppUpdateInfo(
        currentVersion: current,
        latestVersion: latest,
        landingUrl: data['landing_url']?.toString() ?? AppConfig.landingPageUrl,
        notes: data['notes']?.toString(),
      );
    } catch (_) {}
  }

  try {
    final landing = Uri.parse(AppConfig.landingPageUrl);
    final versionUri = landing.replace(path: '/version.json', fragment: '');
    final resp = await http.get(versionUri).timeout(const Duration(seconds: 12));
    if (resp.statusCode == 200) {
      final data = jsonDecode(resp.body);
      if (data is Map && data['version'] != null) {
        return AppUpdateInfo(
          currentVersion: current,
          latestVersion: data['version'].toString(),
          landingUrl: AppConfig.landingPageUrl,
          notes: data['notes']?.toString(),
        );
      }
    }
  } catch (_) {}
  return AppUpdateInfo(
    currentVersion: current,
    latestVersion: current,
    landingUrl: AppConfig.landingPageUrl,
  );
}

Future<bool> wasUpdateDismissed(String latestVersion) async {
  final prefs = await SharedPreferences.getInstance();
  return prefs.getString('dismissedUpdateVersion') == latestVersion;
}

Future<void> dismissUpdate(String latestVersion) async {
  final prefs = await SharedPreferences.getInstance();
  await prefs.setString('dismissedUpdateVersion', latestVersion);
}

Future<bool> openLandingPage(String url) async {
  final uri = Uri.parse(url);
  return launchUrl(uri, mode: LaunchMode.externalApplication);
}

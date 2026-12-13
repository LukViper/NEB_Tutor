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
  return '1.0.6';
}

Future<AppUpdateInfo?> _fromApi(String base, String current) async {
  final resp = await http.get(Uri.parse('$base/api/app-update')).timeout(const Duration(seconds: 20));
  if (resp.statusCode != 200) return null;
  final data = jsonDecode(resp.body);
  if (data is! Map) return null;
  final latest = data['latest_version']?.toString().trim();
  if (latest == null || latest.isEmpty) return null;
  return AppUpdateInfo(
    currentVersion: current,
    latestVersion: latest,
    landingUrl: data['landing_url']?.toString() ?? AppConfig.landingPageUrl,
    notes: data['notes']?.toString(),
  );
}

Future<AppUpdateInfo?> _fromLanding(String current) async {
  final landing = Uri.parse(AppConfig.landingPageUrl);
  final versionUri = landing.replace(path: '/version.json', fragment: '');
  final resp = await http.get(versionUri).timeout(const Duration(seconds: 12));
  if (resp.statusCode != 200) return null;
  final data = jsonDecode(resp.body);
  if (data is! Map || data['version'] == null) return null;
  return AppUpdateInfo(
    currentVersion: current,
    latestVersion: data['version'].toString(),
    landingUrl: AppConfig.landingPageUrl,
    notes: data['notes']?.toString(),
  );
}

AppUpdateInfo _newest(AppUpdateInfo a, AppUpdateInfo b) {
  return isNewer(b.latestVersion, a.latestVersion) ? b : a;
}

Future<AppUpdateInfo?> fetchAppUpdate({String? apiBase}) async {
  final current = await installedAppVersion();
  final bases = <String>[
    if (apiBase != null && apiBase.trim().isNotEmpty) apiBase.trim().replaceAll(RegExp(r'/$'), ''),
    AppConfig.apiBaseUrl.replaceAll(RegExp(r'/$'), ''),
    'https://neb-tutor-api.onrender.com',
  ];

  final futures = <Future<AppUpdateInfo?>>[
    _fromLanding(current),
    ...{for (final b in bases) b}.map((base) => _fromApi(base, current).catchError((_) => null)),
  ];

  AppUpdateInfo? best;
  for (final future in futures) {
    try {
      final info = await future;
      if (info == null) continue;
      best = best == null ? info : _newest(best, info);
    } catch (_) {}
  }
  return best ??
      AppUpdateInfo(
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

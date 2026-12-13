class AppConfig {
  /// Backend base URL.
  /// Android emulator: 10.0.2.2 maps to host loopback.
  /// Physical device: set to your laptop LAN IP.
  static const String apiBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'https://neb-tutor-api.onrender.com',
  );

  static const String appName = 'NEB Tutor';
  static const String gradeLabel = 'Grade 10 · SEE';
  static const String landingPageUrl = 'https://neb-tutor.vercel.app/#download';
}

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'screens/login_screen.dart';
import 'screens/shell_screen.dart';
import 'services/app_state.dart';
import 'theme/app_theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const NebTutorApp());
}

class NebTutorApp extends StatelessWidget {
  const NebTutorApp({super.key});

  @override
  Widget build(BuildContext context) {
    return ChangeNotifierProvider(
      create: (_) => AppState()..init(),
      child: Consumer<AppState>(
        builder: (context, state, _) {
          Widget home;
          if (!state.ready) {
            home = const Scaffold(
              body: Center(child: CircularProgressIndicator()),
            );
          } else if (!state.isAuthenticated) {
            home = const LoginScreen();
          } else {
            home = const ShellScreen();
          }
          return MaterialApp(
            title: 'NEB Tutor',
            debugShowCheckedModeBanner: false,
            theme: AppTheme.light(),
            darkTheme: AppTheme.dark(),
            themeMode: state.darkMode ? ThemeMode.dark : ThemeMode.light,
            home: home,
          );
        },
      ),
    );
  }
}

import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

class AppTheme {
  static const Color forest = Color(0xFF1B4D3E);
  static const Color leaf = Color(0xFF2F6F5E);
  static const Color sand = Color(0xFFF3EDE3);
  static const Color ink = Color(0xFF1A1F1C);
  static const Color clay = Color(0xFFC45C26);
  static const Color mist = Color(0xFFE7F0EC);

  static ThemeData light() {
    final base = ThemeData(
      useMaterial3: true,
      brightness: Brightness.light,
      colorScheme: ColorScheme.fromSeed(
        seedColor: forest,
        primary: forest,
        secondary: clay,
        surface: sand,
        brightness: Brightness.light,
      ),
      scaffoldBackgroundColor: sand,
    );
    return base.copyWith(
      textTheme: GoogleFonts.sourceSerif4TextTheme(base.textTheme).apply(
        bodyColor: ink,
        displayColor: ink,
      ),
      appBarTheme: AppBarTheme(
        backgroundColor: sand,
        foregroundColor: ink,
        elevation: 0,
        titleTextStyle: GoogleFonts.sourceSerif4(
          fontSize: 20,
          fontWeight: FontWeight.w700,
          color: ink,
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: Colors.white.withValues(alpha: 0.92),
        indicatorColor: mist,
        labelTextStyle: WidgetStatePropertyAll(
          GoogleFonts.ibmPlexSans(fontSize: 12, fontWeight: FontWeight.w600),
        ),
      ),
      cardTheme: CardThemeData(
        color: Colors.white,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: BorderSide(color: forest.withValues(alpha: 0.08)),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: forest,
          foregroundColor: Colors.white,
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: Colors.white,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: BorderSide(color: forest.withValues(alpha: 0.2)),
        ),
      ),
    );
  }

  static const Color night = Color(0xFF101613);
  static const Color nightCard = Color(0xFF1C2521);
  static const Color nightInk = Color(0xFFE6EEE9);
  static const Color nightMuted = Color(0xFFB3C2BB);
  static const Color mint = Color(0xFF8FCBB8);

  static Color mutedText(BuildContext context) =>
      Theme.of(context).colorScheme.onSurfaceVariant;

  static ThemeData dark() {
    final scheme = ColorScheme.fromSeed(
      seedColor: mint,
      brightness: Brightness.dark,
    ).copyWith(
      primary: mint,
      onPrimary: night,
      secondary: const Color(0xFFE09A6A),
      surface: nightCard,
      onSurface: nightInk,
      onSurfaceVariant: nightMuted,
      errorContainer: const Color(0xFF5C221C),
      onErrorContainer: const Color(0xFFFFDAD4),
    );
    final base = ThemeData(
      useMaterial3: true,
      brightness: Brightness.dark,
      colorScheme: scheme,
      scaffoldBackgroundColor: night,
    );
    return base.copyWith(
      textTheme: GoogleFonts.sourceSerif4TextTheme(base.textTheme).apply(
        bodyColor: nightInk,
        displayColor: nightInk,
      ),
      appBarTheme: AppBarTheme(
        backgroundColor: night,
        foregroundColor: nightInk,
        elevation: 0,
        titleTextStyle: GoogleFonts.sourceSerif4(
          fontSize: 20,
          fontWeight: FontWeight.w700,
          color: nightInk,
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: nightCard,
        indicatorColor: mint.withValues(alpha: 0.28),
        labelTextStyle: WidgetStatePropertyAll(
          GoogleFonts.ibmPlexSans(fontSize: 12, fontWeight: FontWeight.w600, color: nightInk),
        ),
      ),
      cardTheme: CardThemeData(
        color: nightCard,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: BorderSide(color: mint.withValues(alpha: 0.18)),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: mint,
          foregroundColor: night,
          padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: const Color(0xFF252F2B),
        hintStyle: const TextStyle(color: nightMuted),
        labelStyle: const TextStyle(color: nightMuted),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: BorderSide(color: mint.withValues(alpha: 0.28)),
        ),
      ),
    );
  }
}

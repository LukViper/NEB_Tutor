import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'api_client.dart';

class AppState extends ChangeNotifier {
  AppState({ApiClient? api}) : api = api ?? ApiClient();

  final ApiClient api;

  Map<String, dynamic>? student;
  Map<String, dynamic>? dashboard;
  List<dynamic> subjects = [];
  bool loading = false;
  String? error;
  bool darkMode = false;
  String language = 'en';
  String? customApiBase;

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    darkMode = prefs.getBool('darkMode') ?? false;
    language = prefs.getString('language') ?? 'en';
    customApiBase = prefs.getString('apiBase');
    if (customApiBase != null && customApiBase!.isNotEmpty) {
      // Recreate client with custom base — simple approach: store override on ApiClient via new instance
    }
    await refreshAll();
  }

  ApiClient get client {
    if (customApiBase != null && customApiBase!.isNotEmpty) {
      return ApiClient(baseUrl: customApiBase);
    }
    return api;
  }

  Future<void> setDarkMode(bool value) async {
    darkMode = value;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('darkMode', value);
    notifyListeners();
  }

  Future<void> setLanguage(String value) async {
    language = value;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('language', value);
    if (student != null) {
      try {
        student = await client.patch('/api/students/${student!['id']}', body: {
          'name': student!['name'],
          'preferred_language': value,
          'grade': student!['grade'] ?? '10',
          'learning_preferences': student!['learning_preferences'],
        }) as Map<String, dynamic>;
      } catch (_) {}
    }
    notifyListeners();
  }

  Future<void> setApiBase(String value) async {
    customApiBase = value.trim();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('apiBase', customApiBase!);
    notifyListeners();
    await refreshAll();
  }

  Future<void> refreshAll() async {
    loading = true;
    error = null;
    notifyListeners();
    try {
      student = await client.get('/api/students/default') as Map<String, dynamic>;
      dashboard = await client.get('/api/dashboard/${student!['id']}') as Map<String, dynamic>;
      subjects = await client.get('/api/subjects') as List<dynamic>;
    } catch (e) {
      error = e.toString();
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<Map<String, dynamic>> sendTutorMessage({
    required String message,
    int? sessionId,
    int? subjectId,
    int? chapterId,
    int? topicId,
  }) async {
    final result = await client.post('/api/tutor/message', body: {
      'student_id': student!['id'],
      'message': message,
      'session_id': sessionId,
      'subject_id': subjectId,
      'chapter_id': chapterId,
      'topic_id': topicId,
      'language': language,
    }) as Map<String, dynamic>;
    // Refresh dashboard in background for resume state
    unawaited(refreshQuiet());
    return result;
  }

  Future<void> refreshQuiet() async {
    try {
      if (student == null) return;
      dashboard = await client.get('/api/dashboard/${student!['id']}') as Map<String, dynamic>;
      notifyListeners();
    } catch (_) {}
  }

  Future<Map<String, dynamic>> startAssessment({
    int? topicId,
    int? chapterId,
    int? subjectId,
    String? title,
  }) async {
    return await client.post('/api/assessments', body: {
      'student_id': student!['id'],
      if (topicId != null) 'topic_id': topicId,
      if (chapterId != null) 'chapter_id': chapterId,
      if (subjectId != null) 'subject_id': subjectId,
      if (title != null) 'title': title,
    }) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> submitAnswer(int questionId, String answer) async {
    final result = await client.post('/api/assessments/questions/$questionId/answer', body: {
      'student_id': student!['id'],
      'answer_text': answer,
    }) as Map<String, dynamic>;
    unawaited(refreshQuiet());
    return result;
  }

  Future<Map<String, dynamic>> completeAssessment(int assessmentId) async {
    final result = await client.post('/api/assessments/$assessmentId/complete') as Map<String, dynamic>;
    await refreshQuiet();
    return result;
  }

  Future<Map<String, dynamic>> extractOcr(String filePath, String filename) async {
    return await client.multipart(
      '/api/ocr/extract',
      fieldName: 'file',
      filePath: filePath,
      filename: filename,
    ) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> confirmOcr({
    required String text,
    required String action,
    int? subjectId,
    int? topicId,
  }) async {
    return await client.post('/api/ocr/confirm', body: {
      'student_id': student!['id'],
      'corrected_text': text,
      'action': action,
      'subject_id': subjectId,
      'topic_id': topicId,
    }) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> aiStatus() async {
    return await client.get('/api/ai/status') as Map<String, dynamic>;
  }

  Future<List<dynamic>> listDocuments() async {
    return await client.get('/api/documents') as List<dynamic>;
  }

  Future<Map<String, dynamic>> importDocument({
    required String filePath,
    required String filename,
    required String title,
    int? subjectId,
    String? bookTitle,
    String? edition,
    int? publicationYear,
    String? source,
    bool verify = false,
  }) async {
    final fields = <String, String>{
      'title': title,
      'auto_organize': 'true',
      'verify': verify ? 'true' : 'false',
      'is_sample': 'false',
    };
    if (subjectId != null) fields['subject_id'] = '$subjectId';
    if (bookTitle != null) fields['book_title'] = bookTitle;
    if (edition != null) fields['edition'] = edition;
    if (publicationYear != null) fields['publication_year'] = '$publicationYear';
    if (source != null) fields['source'] = source;
    return await client.multipart(
      '/api/documents/import',
      fieldName: 'file',
      filePath: filePath,
      filename: filename,
      fields: fields,
    ) as Map<String, dynamic>;
  }

  Future<void> verifyDocument(int id) async {
    await client.post('/api/documents/$id/verify', body: {
      'verification_status': 'verified',
    });
    await refreshAll();
  }

  Future<Map<String, dynamic>> createBackup() async {
    return await client.post('/api/backup') as Map<String, dynamic>;
  }
}

void unawaited(Future<void> f) {}

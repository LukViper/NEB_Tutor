import 'dart:convert';

import 'package:http/http.dart' as http;

import '../config/app_config.dart';

class ApiException implements Exception {
  ApiException(this.message, {this.statusCode});
  final String message;
  final int? statusCode;

  @override
  String toString() => message;
}

class ApiClient {
  ApiClient({String? baseUrl, this.authToken}) : baseUrl = baseUrl ?? AppConfig.apiBaseUrl;

  final String baseUrl;
  String? authToken;

  Map<String, String> _headers({bool json = false}) {
    final headers = <String, String>{};
    if (json) headers['Content-Type'] = 'application/json';
    if (authToken != null && authToken!.isNotEmpty) {
      headers['Authorization'] = 'Bearer $authToken';
    }
    return headers;
  }

  Uri _uri(String path, [Map<String, String>? query]) {
    return Uri.parse('$baseUrl$path').replace(queryParameters: query);
  }

  Future<dynamic> get(String path, {Map<String, String>? query}) async {
    final resp = await http.get(_uri(path, query), headers: _headers()).timeout(const Duration(seconds: 30));
    return _decode(resp);
  }

  Future<dynamic> post(String path, {Object? body}) async {
    final resp = await http
        .post(
          _uri(path),
          headers: _headers(json: true),
          body: body == null ? null : jsonEncode(body),
        )
        .timeout(const Duration(seconds: 120));
    return _decode(resp);
  }

  Future<dynamic> patch(String path, {Object? body}) async {
    final resp = await http
        .patch(
          _uri(path),
          headers: _headers(json: true),
          body: body == null ? null : jsonEncode(body),
        )
        .timeout(const Duration(seconds: 30));
    return _decode(resp);
  }

  Future<dynamic> delete(String path) async {
    final resp = await http.delete(_uri(path), headers: _headers()).timeout(const Duration(seconds: 30));
    return _decode(resp);
  }

  Future<dynamic> multipart(
    String path, {
    required String fieldName,
    required String filePath,
    required String filename,
    Map<String, String>? fields,
  }) async {
    final req = http.MultipartRequest('POST', _uri(path));
    req.headers.addAll(_headers());
    if (fields != null) req.fields.addAll(fields);
    req.files.add(await http.MultipartFile.fromPath(fieldName, filePath, filename: filename));
    final streamed = await req.send().timeout(const Duration(seconds: 120));
    final resp = await http.Response.fromStream(streamed);
    return _decode(resp);
  }

  dynamic _decode(http.Response resp) {
    final body = resp.body.isEmpty ? null : jsonDecode(resp.body);
    if (resp.statusCode >= 200 && resp.statusCode < 300) return body;
    final detail = body is Map ? (body['detail'] ?? body.toString()) : resp.body;
    throw ApiException('Request failed (${resp.statusCode}): $detail', statusCode: resp.statusCode);
  }
}

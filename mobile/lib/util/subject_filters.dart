/// CDC/NEB official subjects only — hide SAMPLE shell rows from student UI.
bool isSampleSubjectCode(Object? code) =>
    (code?.toString().toUpperCase() ?? '').contains('SAMPLE');

List<Map<String, dynamic>> officialSubjects(List<dynamic> subjects) {
  return subjects
      .cast<Map<String, dynamic>>()
      .where((s) => !isSampleSubjectCode(s['code']))
      .toList();
}